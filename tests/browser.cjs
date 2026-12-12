const {chromium}=require("playwright");
const path=require("node:path"), fs=require("node:fs"), assert=require("node:assert/strict");
const [url,root,stage]=process.argv.slice(2);
(async()=>{
 const browser=await chromium.launch({channel:process.env.SPT_BROWSER || "chrome",headless:true});
 const page=await browser.newPage({viewport:{width:1540,height:1000},acceptDownloads:true});
 const errors=[];
 page.on("pageerror",e=>{errors.push(e.message);console.error("Page error",e.message);});
 page.on("response",async r=>{if(r.status()>=400 && r.url().includes("/api/")) console.error(r.url(),r.status(),await r.text().catch(()=>""));});
 page.setDefaultTimeout(6200);
 const $=s=>page.locator(s);
 const state=()=>page.evaluate(async()=> (await (await fetch("/api/document",{cache:"no-store"})).json()).data);
 const until=async predicate=>{
   const deadline=Date.now()+10000;
   while(!await predicate()){
     if(Date.now()>deadline) throw Error("Server state did not settle");
     await new Promise(resolve=>setTimeout(resolve,70));
   }
 };
 const wait=async rev=>until(async()=>(await state()).revision>rev);
 const edit=async(fn)=>{const rev=(await state()).revision;await fn();await wait(rev);};
 const click=id=>$("#"+id).click();
 const drop=async(files,x,y)=>{
   const data=await page.evaluateHandle(inputs=>{
     const d=new DataTransfer();
     for(const [name,b64] of inputs) d.items.add(new File([Uint8Array.from(atob(b64),c=>c.charCodeAt(0))],name));
     return d;
   },files.map(f=>[f,fs.readFileSync(path.join(root,f)).toString("base64")]));
   const point=await page.evaluate(([x,y])=>{const p=new DOMPoint(x,y).matrixTransform(document.querySelector("#canvas").getScreenCTM());return {clientX:p.x,clientY:p.y};},[x,y]);
   for(const event of ["dragover","drop"]) await $("#canvas").dispatchEvent(event,{dataTransfer:data,...point});
   await data.dispose();
   await $("#canvas image").first().waitFor();
 };
 try {
  if(stage==="web"){
    await page.goto(require("node:url").pathToFileURL(path.join(root,"courtyard.html")).href);
    const shot=async n=>{if(process.env.SPT_SCREENSHOT)await page.screenshot({path:process.env.SPT_SCREENSHOT.replace(".png","-"+n+".png")});};
    await click("start");
    await $("#screen image").first().waitFor();
    await page.waitForFunction(()=>document.querySelector("#screen").textContent.includes("Bon bini"));
    await shot(1);
    await click("next");
    await page.waitForFunction(()=>document.querySelector('#screen [transform*="rotate(360)"]'));
    assert.equal(await $('#screen path[fill="#08785b"]').count(),1);
    await shot(2);
    await click("next");
    await $("#screen image").first().waitFor();
    await page.waitForFunction(()=>document.querySelector("#screen").textContent.includes("elevation"));
    await shot(3);
    console.log("Offline HTML, final geometry, typography, colors and native artwork passed");
    return;
  }
  await page.goto(url);
  await page.waitForFunction(()=>document.querySelector("#status").textContent==="Ready");
  if(stage==="restart") {
    assert.equal((await page.evaluate(async()=> (await (await fetch("/api/recovery")).json()).data)).length>=2,true);
    await page.getByRole("button",{name:"Recover",exact:true}).click();
    await page.waitForFunction(()=>document.querySelector("#canvas image"));
    assert.equal((await state()).slide.elements.length,3);
    await click("uploads");
    await $(".asset-thumb").first().waitFor();
    assert.equal(await $(".asset-thumb").count(),2);
    await edit(()=>$(".asset-thumb").first().click());
    assert.equal((await state()).slide.elements.length,4);
    console.log("Restart recovery and cross-session asset reuse passed");
    return;
  }
  await click("insertShape");
  const object=$("#canvas [data-object]").first();
  await object.dblclick();
  await $("#inlineText").fill("Bon dia\n世界");
  await edit(()=>$("#canvas").click({position:{x:10,y:12}}));
  await page.waitForFunction(()=>document.querySelector("#canvas .slide-text")?.innerText.includes("Bon dia"));
  assert.equal((await state()).slide.elements[0].payload.paragraphs[1].runs[0].text,"\u4e16\u754c");
  await object.click(); await $("#canvas").press("F2");await $("#inlineText").fill("cancel");await $("#inlineText").press("Escape");
  assert.equal((await state()).slide.elements[0].payload.paragraphs[0].runs[0].text,"Bon dia");
  await object.click();
  console.log("Shape edit, Unicode, commit and cancel passed");
  await click("openTimeline");
  await $("#timeProp").selectOption("rotation");
  await $("#timeValue").fill("3");await $("#timeValue").press("Tab");
  await page.waitForFunction(()=>document.querySelector("#timeHint").textContent.includes("Base editing"));
  await $("#timeKey").fill("360");await edit(()=>click("timeAdd"));
  await $(".time-key").first().waitFor();
  await $("#timeProp").selectOption("fill_color");
  await $("#timeKey").fill("#ff0011");await edit(()=>click("timeAdd"));
  await page.waitForFunction(()=>document.querySelectorAll(".time-key").length===4);
  await $("#timeValue").fill("1.5");await $("#timeValue").press("Tab");
  await page.waitForFunction(()=>document.querySelector("#canvas [data-object]")?.getAttribute("transform")?.includes("rotate(180)"));
  assert.equal((await state()).slide.elements[0].transform.rotation,0);
  await click("vertices");
  await $("#vertexX").fill("0.12");
  await edit(()=>click("vertexMove"));
  await page.waitForFunction(()=>document.querySelectorAll(".time-key").length===7);
  await click("vertexDone");
  await click("timePlay");
  await click("timePause");await click("timeStop");await click("timeClose");
  console.log("Timeline, synchronized colors and rotation, vertex recording and scrubbing passed");
  await $("#zoom").evaluate(el=>{el.value="150";el.dispatchEvent(new Event("input"));});
  await edit(()=>drop(["garden.png"],440,275));
  const b=(await state()).slide.elements[1].bounds;
  assert.ok(Math.abs(b.x+b.width/2-440)<2 && Math.abs(b.y+b.height/2-275)<2);
  await edit(()=>click("undo"));
  await edit(()=>drop(["garden.png","roof.sdrw"],400,250));
  const after=await state();
  assert.equal(after.slide.elements.length,3);
  assert.notEqual(after.slide.elements[1].bounds.x,after.slide.elements[2].bounds.x);
  await click("uploads");
  await $(".asset-thumb").first().waitFor();
  assert.equal(await $(".asset-thumb").count(),2);
  const sizes=await $(".asset-thumb img").evaluateAll(async nodes=>Promise.all(nodes.map(async n=>{await n.decode();return n.naturalWidth;})));
  assert.ok(sizes.every(Boolean));
  await click("uploadsClose");
  const downloaded=page.waitForEvent("download");
  await click("saveDeck");await (await downloaded).saveAs(path.join(root,"test.spt"));
  await edit(()=>click("insertText"));
  await edit(()=>click("undo"));
  await until(()=>page.evaluate(async()=>{const r=(await (await fetch("/api/save",{cache:"no-store"})).json()).data;return r.time>0 && r.revision=== (await (await fetch("/api/document",{cache:"no-store"})).json()).data.revision;}));
  console.log("Zoomed file drop, multi-drop, SDRW previews, undo, deduplication, download and autosave passed");
 } catch(e) {
   if(stage!=="web") console.log((await state()).slide.timeline.tracks.map(t=>[t.property,t.keyframes.length]));
   console.log(await page.evaluate(()=>[document.querySelector("#canvas [data-object]")?.getAttribute("transform"),document.getElementById("status")?.textContent,document.getElementById("timeHint")?.textContent,document.getElementById("saveState")?.textContent]));
   if (process.env.SPT_SCREENSHOT) await page.screenshot({path:process.env.SPT_SCREENSHOT});
   throw e;
 } finally {
  await browser.close();
  assert.deepEqual(errors,[]);
 }
})().catch(err=>{console.error(err);process.exitCode=1;});
