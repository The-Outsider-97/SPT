const {chromium}=require("playwright");
const path=require("node:path"), fs=require("node:fs"), assert=require("node:assert/strict");
const [url,root,stage]=process.argv.slice(2);
(async()=>{
 const browser=await chromium.launch({channel:process.env.SPT_BROWSER || "chrome",headless:true});
 const page=await browser.newPage({viewport:{width:1540,height:1000},acceptDownloads:true});
 const errors=[];
 page.on("pageerror",e=>{errors.push(e.message);console.error("Page error",e.message);});
 page.on("response",async r=>{if(r.status()>=400 && r.url().includes("/api/") && !r.url().includes("broken.png")) console.error(r.url(),r.status(),await r.text().catch(()=>""));});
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
 const drop=async(files,x,y,altKey=false)=>{
   const data=await page.evaluateHandle(inputs=>{
     const d=new DataTransfer();
     for(const [name,b64] of inputs) d.items.add(new File([Uint8Array.from(atob(b64),c=>c.charCodeAt(0))],name));
     return d;
   },files.map(f=>[f,fs.readFileSync(path.join(root,f)).toString("base64")]));
   const point=await page.evaluate(([x,y])=>{const p=new DOMPoint(x,y).matrixTransform(document.querySelector("#canvas").getScreenCTM());return {clientX:p.x,clientY:p.y};},[x,y]);
   for(const event of ["dragover","drop"]) await $("#canvas").dispatchEvent(event,{dataTransfer:data,altKey,...point});
   await data.dispose();
   await $("#canvas image").first().waitFor();
 };
 try {
  if(stage==="dynamic-web" || stage==="dynamic-live"){
    const live=stage==="dynamic-live";
    if(live){
      await page.goto(url);
      if(await $("#home").isVisible())await click("homeBtn");
      await click("present");await page.waitForURL("**/present.html");
    }else{
      await page.goto(require("node:url").pathToFileURL(path.join(root,"dynamic.html")).href);
      await click("start");
    }
    const model=$("#screen canvas[data-model-viewport]");
    await model.waitFor();
    await page.waitForFunction(()=>document.querySelector("#screen canvas[data-model-viewport]")?.dataset.modelReady==="true",{},{timeout:20000});
    const pixels=()=>model.evaluate(c=>c.toDataURL());
    const alpha=await model.evaluate(c=>{const a=c.getContext("2d").getImageData(0,0,c.width,c.height).data;let filled=0;for(let i=3;i<a.length;i+=4)if(a[i])filled++;return [filled,c.width*c.height];});
    assert.ok(alpha[0]>0 && alpha[0]<alpha[1],"Expected rendered geometry with transparent background");
    const before=await pixels();
    await page.waitForTimeout(1000);
    assert.notEqual(await pixels(),before,"Auto-rotation must change real rendered pixels");
    await model.evaluate(c=>window.originalViewport=c);
    await model.press("ArrowRight");
    await page.waitForTimeout(500);
    assert.ok((await $("#screen").textContent()).includes("First slide"));
    const next=()=>live?$('[data-control="next"]').click():click("next");
    await next();
    await page.waitForFunction(()=>document.querySelector("#screen").textContent.includes("Second slide"));
    assert.equal(await model.evaluate(c=>c===window.originalViewport),true,"Persistent model retains viewport identity");
    assert.deepEqual(errors,[]);
    console.log(stage+" passed: actual GPU pixels, auto-rotation, keyboard isolation and persistent viewport");
    return;
  }
  if(stage==="layers-web" || stage==="layers-live"){
    const live=stage==="layers-live";
    if(live){await page.goto(url);if(await $("#home").isVisible())await click("homeBtn");await click("present");await page.waitForURL("**/present.html");}
    else {await page.goto(require("node:url").pathToFileURL(path.join(root,"layers.html")).href);await click("start");}
    const waitSlide=words=>page.waitForFunction(words=>document.querySelector("#screen").textContent.includes(words),words);
    await waitSlide("First slide");
    const layer=page.locator("#screen [data-superimposed-plane]");
    await layer.waitFor();
    assert.equal(await layer.locator("[data-object]").count(),3);
    await layer.evaluate(n=>window.originalPlane=n);
    const point=async(x,y)=>page.evaluate(([x,y])=>{const p=new DOMPoint(x,y).matrixTransform(document.querySelector("#screen").getScreenCTM());return{x:p.x,y:p.y};},[x,y]);
    const clickPoint=async(x,y)=>{const p=await point(x,y);await page.mouse.click(p.x,p.y);};
    await clickPoint(100,185);
    await page.waitForTimeout(500);
    assert.ok((await $("#screen").textContent()).includes("First slide"));
    await clickPoint(350,185);
    await waitSlide("Second slide");
    assert.equal(await layer.evaluate(n=>n===window.originalPlane),true);
    await page.getByRole("link",{name:"Open detail",exact:true}).press("Enter");
    await waitSlide("Third slide");
    assert.equal(await layer.locator("[data-object]").count(),3);
    assert.deepEqual(errors,[]);
    console.log(stage+" passed");
    return;
  }
  if(stage==="automatic-web" || stage==="automatic-live"){
    const live=stage==="automatic-live", feedback=live?"#endMessage":"#interactionFeedback";
    if(live){
      await page.goto(url);if(await $("#home").isVisible())await click("homeBtn");
      await click("present");
      await page.waitForURL("**/present.html");
    }else{
      await page.emulateMedia({reducedMotion:"no-preference"});
      await page.goto(require("node:url").pathToFileURL(path.join(root,"automatic.html")).href);
      await click("start");
    }
    const message=async value=>await page.waitForFunction(([selector,value])=>document.querySelector(selector)?.textContent===value,[feedback,value]);
    await message("Count changed.");
    assert.equal(await page.locator('#screen .show-link[aria-label="Entry increments count"]').count(),0);
    // A real pointer gesture starting on a control must never become slide advancement.
    const pointer = await page.evaluate(() => {
      const matrix = document.querySelector("#screen").getScreenCTM();
      const p = (x,y) => {const a = new DOMPoint(x,y).matrixTransform(matrix);return {x:a.x,y:a.y};};
      return {control:p(200,425),blank:p(850,450)};
    });
    for (const [from,to] of [[pointer.control,pointer.blank],[pointer.blank,pointer.control]]) {
      await page.mouse.move(from.x,from.y);
      await page.mouse.down();
      await page.mouse.move(to.x,to.y,{steps:5});
      await page.mouse.up();
      await page.waitForTimeout(650);
      assert.equal(await page.locator(feedback).textContent(),"Count changed.");
      assert.ok(await page.locator("#screen").textContent().then(s=>s.includes("Automatic events")));
      assert.equal(await page.locator('#screen .show-link[aria-label="Increment count"]').count(),1);
      assert.ok(await page.locator("#screen [data-object]").evaluateAll(nodes=>nodes.some(n=>n.textContent.trim()==="1")));
    }
    await page.getByRole("button",{name:"Increment count",exact:true}).press("Enter");
    await page.waitForFunction(()=>[...document.querySelectorAll("#screen [data-object]")].some(n=>n.textContent.trim()==="2"));
    const next=()=>live?$('[data-control="next"]').click():click("next");
    await page.mouse.click(pointer.blank.x,pointer.blank.y);
    await message("Cue settled.");
    await next();
    await message("Departed.");
    if(live) await $('[data-control="back"]').click(); else await click("back");
    await message("Count changed.");
    await page.waitForFunction(()=>[...document.querySelectorAll("#screen [data-object]")].some(n=>n.textContent.trim()==="3"));
    if(live){
      const audience=await page.evaluate(async()=>(await (await fetch("/api/show/frame?view=audience")).json()).data);
      assert.equal("session_values" in audience,false);
      assert.equal("automatic_trace" in audience,false);
      await click("exit");
    }
    assert.deepEqual(errors,[]);
    console.log(stage+" passed");
    return;
  }
    if(stage==="quiz-author"){
    await page.goto(url);
    if(await $("#home").isVisible())await click("homeBtn");
    await $("#interactionWorkspace summary").click();
    await click("interactionGraph");
    const graph=page.getByRole("group",{name:"Visual navigation graph"});
    await graph.waitFor();
    assert.equal(await graph.locator("[data-graph-slide]").count(),2);
    await graph.locator("[data-graph-slide] svg g").first().waitFor();
    await page.getByLabel("Filter",{exact:true}).fill("Explanation");
    assert.ok(await graph.locator("[data-graph-slide]").count()>=1);
    await graph.getByRole("button",{name:/Open .*Explanation/}).press("Enter");
    await page.waitForFunction(()=>document.querySelector("#slidePick")?.selectedOptions[0]?.textContent.includes("Explanation"));
    await click("interactionVariables");
    await page.getByText("Show references",{exact:true}).first().click();
    await page.getByText(/assignment · /).first().waitFor();
    assert.deepEqual(errors,[]);
    console.log("quiz-author passed");
    return;
  }
  if(stage==="quiz-web" || stage==="scenario-web"){
    await page.emulateMedia({reducedMotion:"reduce"});
    await page.goto(require("node:url").pathToFileURL(path.join(root,stage.replace("-web",".html"))).href);
    await click("start");
    const activate=name=>page.getByRole("button",{name,exact:true}).press("Enter");
    if(stage==="quiz-web"){
      await activate("See explanation");
      await page.waitForFunction(()=>document.querySelector("#interactionFeedback").textContent==="Answer first.");
      await activate("Mutable default");
      await page.waitForFunction(()=>document.querySelector("#interactionFeedback").textContent==="Try again.");
      assert.equal(await page.evaluate(()=>document.activeElement.getAttribute("aria-label")),"Mutable default");
      await activate("Dataset snapshot");
      await page.waitForFunction(()=>document.querySelector("#screen").textContent.includes("Answer recorded."));
      await activate("Dataset snapshot");
      await page.waitForFunction(()=>document.querySelector("#interactionFeedback").textContent==="Already answered.");
      await activate("See explanation");
      await page.waitForFunction(()=>document.querySelector("#screen").textContent.includes("Why a snapshot?"));
      assert.equal(await page.evaluate(()=>document.activeElement.id),"screen");
      await activate("Return to question");
      await page.waitForFunction(()=>document.querySelector("#screen").textContent.includes("Answer recorded."));
    }else{
      await activate("0%");
      await page.waitForFunction(()=>[...document.querySelectorAll("#screen [data-object]")].some(n=>n.textContent.trim()==="40")&&[...document.querySelectorAll("#screen [data-object]")].some(n=>n.textContent.trim()==="80"));
      await activate("100%");
      await page.waitForFunction(()=>[...document.querySelectorAll("#screen [data-object]")].some(n=>n.textContent.trim()==="90")&&[...document.querySelectorAll("#screen [data-object]")].some(n=>n.textContent.trim()==="60"));
    }
    assert.deepEqual(errors,[]);
    console.log(stage+" passed");
    return;
  }
  if(stage==="history-web"){
    await page.emulateMedia({reducedMotion:"reduce"});
    await page.goto(require("node:url").pathToFileURL(path.join(root,"history.html")).href);
    assert.equal(await $("#screen [role=link]").count(),0);
    await click("start");
    const open=()=>page.getByRole("link",{name:"Open shared detail",exact:true});
    const back=()=>page.getByRole("link",{name:"Return to previous visit",exact:true});
    await click("next");   // origin cue
    await open().press("Enter");
    await page.waitForFunction(()=>document.querySelector("#where").textContent==="3 / 4");
    await click("next");   // detail cue; return must not merely step back a cue
    await back().press("Enter");
    await page.waitForFunction(()=>document.querySelector("#where").textContent==="1 / 4");
    await click("next");   // restored origin cue means next goes to the second origin
    await page.waitForFunction(()=>document.querySelector("#where").textContent==="2 / 4");
    await open().click();
    await back().click();
    await page.waitForFunction(()=>document.querySelector("#where").textContent==="2 / 4");
    await click("next");
    await page.waitForFunction(()=>document.querySelector("#where").textContent==="4 / 4");
    assert.deepEqual(errors,[]);
    console.log("Offline history return, both origins, restored cue, keyboard and pointer passed");
    return;
  }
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
    // The current example builds the drawing on click before advancing to the elevation.
    await click("next");
    await page.waitForFunction(()=>document.querySelector("#screen").textContent.includes("The pavilion"));
    await click("next");
    await $("#screen image").first().waitFor();
    await page.waitForFunction(()=>document.querySelector("#screen").textContent.includes("elevation"));
    await shot(3);
    console.log("Offline HTML, final geometry, typography, colors and native artwork passed");
    return;
  }
  await page.goto(url);
  await page.waitForFunction(()=>document.querySelector("#status").textContent==="Ready");
  if(stage!=="restart"&&await page.locator("#home").isVisible())await page.locator("#homeBtn").click();   // the restart stage recovers from Home itself
  if(stage==="professional-authoring"){
    const palette=async name=>{
      await click("commandSearch");
      await $('dialog input[type="search"]').fill(name);
      await $('.command-results button').filter({has:page.getByText(name,{exact:true})}).click();
    };
    const initial=await state();
    assert.ok(Array.isArray(initial.sections),"Native section companion is required");
    const [source,target]=initial.slide.elements;
    assert.equal(initial.slides.length,3);
    const object=id=>page.locator('#canvas [data-object="'+id+'"]');
    await object(source.id).click();
    await palette("Copy formatting");
    await object(target.id).click();
    await palette("Apply formatting");
    const format=page.getByRole("dialog",{name:"Apply copied formatting"});
    const rev=(await state()).revision;
    await format.getByRole("button",{name:"Apply",exact:true}).click();
    await until(async()=>(await state()).revision>rev);
    const styled=await state(), item=styled.slide.elements.find(e=>e.id===target.id);
    assert.equal(styled.revision,rev+1);
    assert.equal(item.style.fill,source.style.fill);
    assert.deepEqual(item.payload,target.payload);
    assert.deepEqual(item.bounds,target.bounds);
    await $( "#canvas").focus();await page.keyboard.press("Control+z");
    await until(async()=>(await state()).slide.elements.find(e=>e.id===target.id).style.fill===target.style.fill);
    await palette("Manage sections");
    const manager=page.getByRole("dialog",{name:"Manage sections"});
    await manager.getByLabel(/Second/).check();
    await manager.getByRole("button",{name:"New section from selection…"}).click();
    const prompt=page.getByRole("dialog",{name:"Create section"});
    await prompt.getByLabel("Section name").fill("Part A");
    await prompt.getByRole("button",{name:"Create",exact:true}).click();
    await until(async()=>(await state()).sections.some(s=>s.name==="Part A"));
    const added=(await state()).sections.find(s=>s.name==="Part A");
    assert.deepEqual(added.slide_ids,initial.slides.slice(0,2).map(s=>s.id));
    await manager.getByText("Part A · 2 slides",{exact:true}).click();
    const cloneRev=(await state()).revision;
    await manager.getByRole("button",{name:"Duplicate Part A",exact:true}).click();
    await until(async()=>(await state()).sections.length===2);
    const duplicated=await state();
    assert.equal(duplicated.revision,cloneRev+1);
    assert.equal(duplicated.slides.length,5);
    assert.equal(duplicated.sections[1].slide_ids.length,2);
    assert.ok(duplicated.sections[1].slide_ids.every(id=>!added.slide_ids.includes(id)));
    await manager.locator(".dialog-actions").getByRole("button",{name:"Close",exact:true}).click();
    await $( "#canvas").focus();await page.keyboard.press("Control+z");
    await until(async()=>(await state()).sections.length===1 && (await state()).slides.length===3);
    const grip=page.getByRole("separator",{name:"Resize slides and templates panel"});
    const old=Number(await grip.getAttribute("aria-valuenow"));
    await grip.focus();await page.keyboard.press("ArrowRight");
    assert.equal(Number(await grip.getAttribute("aria-valuenow")),old+16);
    await page.reload();await page.waitForFunction(()=>/^(Ready|Changes in memory)/.test(document.querySelector("#status").textContent));   // the server still holds the edited deck, and says so
    if(await $("#home").isVisible())await click("homeBtn");
    assert.equal(Number(await grip.getAttribute("aria-valuenow")),old+16);
    await palette("Reset workspace layout");
    await until(async()=>Number(await grip.getAttribute("aria-valuenow"))===208);
    console.log("Professional authoring: native section create/duplicate/undo, format copy/undo, workspace resize/restore/reset passed");
    return;
  }
  if(stage==="commands"){
    const before=await state();
    const search=$('dialog input[type="search"]');
    const result=name=>$('.command-results button').filter({has:page.getByText(name,{exact:true})});
    await click("commandSearch");await search.fill("delete selected objects");
    const unavailable=result("Delete selected objects");
    assert.equal(await unavailable.getAttribute("aria-disabled"),"true");
    await unavailable.dispatchEvent("click");
    assert.equal((await state()).revision,before.revision);
    await page.keyboard.press("Escape");
    assert.equal(await page.evaluate(()=>document.activeElement.id),"commandSearch");
    await $("#canvas").focus();
    await page.keyboard.press("Control+k");await search.fill("add slide");
    await search.press("ArrowDown");
    assert.equal((await state()).revision,before.revision,"Highlighting must not execute a command");
    await page.keyboard.press("Enter");
    await until(async()=>(await state()).slides.length===before.slides.length+1);
    const added=await state();
    assert.equal(added.revision,before.revision+1,"One command, one native transaction");
    await until(async()=>await $("#undo").isEnabled());
    await $("#canvas").focus();await page.keyboard.press("Control+z");
    await until(async()=>(await state()).slides.length===before.slides.length);
    await click("commandSearch");await search.fill("Conclusion");
    await result("2 · Conclusion").click();
    await page.waitForFunction(()=>document.querySelector("#slideTitle").value==="Conclusion");   // the server holds no "current slide"; the editor does
    await $("#canvas").focus();
    await $("#canvas").dispatchEvent("keydown",{key:"k",ctrlKey:true,isComposing:true});
    assert.equal(await search.count(),0,"IME must not invoke command search");
    await click("commandSearch");await search.fill("slide sorter");
    await result("Slide sorter").click();
    const sorter=$("dialog .slide-sorter");
    await sorter.locator('input[type="search"]').fill("Conclusion");
    assert.equal(await sorter.locator(".sorter-card").count(),1);
    const order=(await state()).slides.map(s=>s.id);
    await sorter.getByRole("button",{name:"Move up: 2 · Conclusion",exact:true}).click();
    await until(async()=>(await state()).slides[0].id===order[1]);
    await sorter.getByRole("button",{name:"Move down: 1 · Conclusion",exact:true}).waitFor();
    await page.keyboard.press("Escape");
    await $("#canvas").focus();await page.keyboard.press("Control+z");
    await until(async()=>(await state()).slides[0].id===order[0]);
    await click("commandSearch");await search.fill("delete slide");
    await result("Delete slide").click();
    await page.getByRole("dialog",{name:"Delete slide?"}).waitFor();
    const rev=(await state()).revision;
    await page.keyboard.press("Escape");
    assert.equal((await state()).revision,rev,"Cancel deletion must not mutate the deck");
    await page.setViewportSize({width:560,height:800});
    await click("commandSearch");await search.fill("undo");
    assert.ok(await result("Undo").isVisible());
    await page.keyboard.press("Escape");
    console.log("Command palette and sorter: disabled action, focus return, keyboard activation, one revision, undo, slide navigation, IME, reorder, cancellation and narrow window passed");
    return;
  }
  if(stage==="morph"){
    const before=await state();
    const [a,b,t]=before.slide.object_ids;
    const select=async(id,add=false)=>$('#canvas [data-object="'+id+'"]').click({modifiers:add?["Shift"]:[]});
    await select(a);await select(b,true);await click("createMorph");
    const silhouette=$("#morphPreview path[data-morph]");
    await silhouette.waitFor();
    assert.equal(await $("#morphFrom").inputValue(),a);
    assert.equal(await $("#morphTo").inputValue(),b);
    const mid=await silhouette.getAttribute("d");
    assert.ok(mid.split(" ").length>=48);
    const bounds=await silhouette.evaluate(node=>{const b=node.getBBox();return [b.width,b.height];});
    assert.ok(bounds[0]>=187 && bounds[0]<=191 && bounds[1]>=179 && bounds[1]<=181);
    await click("reverseMorph");
    await until(async()=>await $("#morphFrom").inputValue()===b);
    await click("reverseMorph");
    await $("#morphMode").selectOption("guided");
    await $(".morph-guides circle").first().waitFor();
    await $("#morphMode").selectOption("auto");
    await click("previewMorphPair");
    await silhouette.waitFor();
    if(process.env.SPT_SCREENSHOT)await page.screenshot({path:process.env.SPT_SCREENSHOT.replace(".png","-pair.png")});
    await edit(()=>click("saveMorph"));
    await edit(()=>click("undo"));assert.equal((await state()).slide.timeline.tracks.length,0);
    await edit(()=>click("redo"));
    await select(b);await select(t,true);await click("createMorph");
    await silhouette.waitFor();
    assert.equal(await $("#morphText").inputValue(),"whole");
    assert.equal(await $("#morphFrom").inputValue(),b);
    assert.equal(await $("#morphTo").inputValue(),t);
    await $("#morphText").selectOption("character");
    await edit(()=>click("saveMorph"));
    assert.deepEqual((await state()).slide.timeline.tracks.map(t=>t.morph.to),[b,t]);
    await select(t);
    await $('[aria-controls="tabTransition"]').click();
    await click("linkMorph");
    await $("#morphTo").selectOption({index:1});
    await click("morphLink");
    await $("#morphMatches button").filter({hasText:"link"}).first().waitFor();
    await $("#morphFrom").selectOption({index:0});
    await $("#morphTo").selectOption({index:0});
    await click("morphLink");
    await until(async()=>await $("#morphMatches button").filter({hasText:"link"}).count()===2);
    await click("previewMorphRoute");await silhouette.first().waitFor();
    if(process.env.SPT_SCREENSHOT)await page.screenshot({path:process.env.SPT_SCREENSHOT.replace(".png","-route.png")});
    await edit(()=>click("saveMorph"));
    await until(async()=>await $("#transition").inputValue()==="morph");
    const target=await page.evaluate(async id=>(await (await fetch("/api/document?slide="+id)).json()).data,before.slides[1].id);
    assert.equal(target.slide.transition.morph.links.length,2);
    await click("previewTransition");await $("#canvas [data-morph]").first().waitFor();
    await click("present");
    await page.waitForURL("**/present.html");
    const pending=page.context().waitForEvent("page");
    await page.getByText("Open audience window").click();
    const audience=await pending;
    await audience.locator("#screen [data-object]").first().waitFor();
    await $('[data-control="next"]').click();
    await Promise.all([page,audience].map(p=>p.locator("#screen path[data-morph]").first().waitFor()));
    await audience.close();
    await page.goto(require("node:url").pathToFileURL(path.join(root,"morph.html")).href);
    await click("start");
    for(let i=0;i<2;i++){
      await click("next");await $("#screen path[data-morph]").first().waitFor();
      await $("#screen path[data-morph]").first().waitFor({state:"detached"});
    }
    await click("next");
    await click("next");await $("#screen path[data-morph]").first().waitFor();
    await click("next");await click("next");
    await $("#screen path[data-morph]").first().waitFor();
    await $("#screen path[data-morph]").first().waitFor({state:"detached"});
    await page.evaluate(()=>{
      window.morphPaints=[];
      const screen=document.getElementById("screen");
      new MutationObserver(()=>{
        if(screen.querySelectorAll("path[data-morph]").length===3) window.morphPaints.push(performance.now());
      }).observe(screen,{childList:true});
    });
    await click("next");await until(async()=>await $("#screen path[data-morph]").count()===3);
    await $("#screen path[data-morph]").first().waitFor({state:"detached"});
    const times=await page.evaluate(()=>window.morphPaints);
    assert.ok(times.length>1);
    console.log("Three-pair HTML route, SVG updates per second",((times.length-1)*1000/(times.at(-1)-times[0])).toFixed(1));
    await click("back");await until(async()=>await $("#screen path[data-morph]").count()===3);
    await page.emulateMedia({reducedMotion:"reduce"});await click("next");
    assert.equal(await $("#screen path[data-morph]").count(),0);
    console.log("Morph editor, sampled silhouettes, undo/redo, pair links, dual screens, offline forward/back and reduced motion passed");
    return;
  }
  if(stage==="agents" || stage==="review"){
    const output = $("#assistantOutput");
    const assistant = () => $('[aria-controls="tabAssistant"]').click();
    const button = name => page.getByRole("button", {name, exact:true});
    const check = kind => $('[data-check="'+kind+'"]');
    const complete = async () => {
      await button("Check again").waitFor({timeout:135000});
      assert.doesNotMatch(await output.innerText(), /unavailable/);
      if (process.env.SPT_SCREENSHOT) await page.screenshot({path:process.env.SPT_SCREENSHOT});
    };
    const initial = await state();
    await assistant();
    if(stage==="review"){
      await $("#reviewScope").selectOption("selection");
      await click("slideChecks");
      await output.getByText(/Select one or more objects/).waitFor();
      await $("#reviewScope").selectOption("deck");
      await click("slideChecks");
      await complete();
      assert.equal((await state()).revision,initial.revision);
      await check("slides").getByRole("button",{name:"Slide 1 · Title"}).click();
      assert.ok(await $("#slideTitle").evaluate(el=>el===document.activeElement));
      await $("#slideTitle").fill("Design options");
      await edit(()=>$("#slideTitle").press("Tab"));
      await output.getByText(/Previous results have expired/).waitFor();
      await button("Check again").click();
      await complete();
      assert.match(await check("slides").innerText(),/no visible objects/);
      // Deliver a real response after editing to ensure an older result cannot repaint the panel.
      let resume;
      const gate = new Promise(resolve => { resume = resolve; });
      let markHeld;
      const held = new Promise(resolve => { markHeld = resolve; });
      await page.route("**/api/docs/*/assistant/slides", async route => {
        const response = await route.fetch();
        markHeld();
        await gate;
        await route.fulfill({response});
      }, {times:1});
      await click("slideChecks");
      await held;
      await $("#slideTitle").fill("Updated during review");
      await edit(()=>$("#slideTitle").press("Tab"));
      await output.getByText(/Previous results have expired/).waitFor();
      const delivered = page.waitForResponse("**/api/docs/*/assistant/slides");
      resume();
      await delivered;
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      assert.match(await output.innerText(),/Previous results have expired/);
      await click("agentStatus");
      await output.getByText(/0 calls recorded/).waitFor();
      console.log("Review scope, native checks, field navigation, expiry and lazy agent status passed");
      return;
    }
    await $("#canvas [data-object]").first().click();
    await $("#reviewScope").selectOption("selection");
    await click("privacyCheck");
    await complete();
    assert.doesNotMatch(await output.innerText(), /Email address/);
    await click("share");
    await button("Review deck").click();
    await complete();
    assert.equal(await $("#reviewScope").inputValue(),"deck");
    assert.equal((await state()).revision,initial.revision);
    assert.match(await check("privacy").innerText(),/Email address/);
    assert.doesNotMatch(await check("privacy").textContent(),/@example/);
    await check("privacy").getByRole("button",{name:/Slide 2/}).first().click();
    await page.waitForFunction(()=>document.querySelector("#notes")===document.activeElement);
    const correction=check("proofread").getByRole("combobox",{name:/Correction for examplle/});
    await check("proofread").getByRole("button",{name:/Slide 1/}).first().click();
    await page.waitForFunction(()=> {
      const field = document.querySelector("#objectText");
      return field === document.activeElement && field.value.slice(field.selectionStart, field.selectionEnd) === "examplle";
    });
    await correction.selectOption({label:"example"});
    await edit(()=>button("Apply selected (1)").click());
    await output.getByText("Whole deck · revision " + (initial.revision+1), {exact:true}).waitFor({timeout:45000});
    await complete();
    assert.equal(await check("proofread").locator("mark").filter({hasText:"examplle"}).count(),0);
    await click("agentChanges");
    await output.getByText("The record is intact.").waitFor({timeout:45000});
    assert.match(await output.innerText(),/Corrected 1/);
    await edit(()=>click("undo"));
    await $("#slidePick").selectOption(initial.slide.id);
    await page.waitForFunction(()=>document.querySelector("#canvas").textContent.includes("examplle"));
    await click("fromDocument");
    await $("#documentFile").setInputFiles({name:"review.md", mimeType:"text/markdown", buffer:Buffer.from("# One\n\nDesign.\n\n# Two\n\n"+"A longer sentence. ".repeat(14))});
    await button("Read document").click();
    await button("Clear").waitFor({timeout:45000});
    await button("Clear").click();
    await $("#plan-1").check();
    await page.getByText("1 of 2 selected").waitFor();
    await page.getByText("Preview speaker notes").click();
    await edit(()=>button("Add slides").click());
    assert.equal((await state()).slides.length,3);
    await page.waitForFunction(()=>document.querySelector("#slideTitle").value==="Two");
    assert.match(await $("#notes").inputValue(),/A longer sentence/);
    await edit(()=>click("undo"));
    assert.equal((await state()).slides.length,2);
    console.log("Real privacy, scoped review, English correction, provenance, selective Reader import and undo passed");
    return;
  }
  if(stage==="history-live"){
    await click("present");
    await page.waitForURL("**/present.html");
    const open=()=>page.getByRole("link",{name:"Open shared detail",exact:true});
    const back=()=>page.getByRole("link",{name:"Return to previous visit",exact:true});
    const at=async (slide,cue)=>await page.waitForFunction(([s,c])=>
      document.querySelector("#progress").textContent.startsWith("Slide "+s+" of 4 · Cue "+c+" of"),[slide,cue]);
    await at(1,0);
    await $('[data-control="next"]').click();
    await at(1,1);
    await open().press("Enter");
    await at(3,0);
    await $('[data-control="next"]').click();
    await at(3,1);
    await back().press("Enter");
    await at(1,1);
    await $('[data-control="next"]').click();
    await at(2,0);
    await open().click();
    await at(3,0);
    await back().click();
    await at(2,0);
    await $('[data-control="next"]').click();
    await at(4,0);
    assert.deepEqual(errors,[]);
    await click("exit");
    console.log("Native presenter history return and cue restoration passed");
    return;
  }
  if(stage==="show"){
    await click("present");
    await page.waitForURL("**/present.html");
    await page.waitForFunction(()=>document.querySelector("#showNotes")?.textContent.includes("Presenter-only notes"));
    const pending=page.context().waitForEvent("page");
    await page.getByText("Open audience window").click();
    const audience=await pending;
    audience.on("pageerror",e=>errors.push(e.message));
    await audience.locator("#screen image").first().waitFor({timeout:8000});
    assert.equal(await audience.locator("#showNotes").textContent(),"");
    const result=await audience.evaluate(async()=>(await (await fetch("/api/show/frame?view=audience")).json()).data);
    assert.equal("notes" in result,false);
    await $('[data-control="next"]').click();
    await page.waitForFunction(()=>document.querySelector('#screen [transform*="rotate(360)"]'));
    await audience.waitForFunction(()=>document.querySelector('#screen [transform*="rotate(360)"]'),null,{timeout:8500});
    const snapshot=p=>p.locator("#screen [data-object]").evaluateAll(nodes=>nodes.map(node=>[
      node.getAttribute("transform"), node.querySelector("path")?.getAttribute("d"), node.querySelector("path")?.getAttribute("fill"), node.textContent]));
    assert.deepEqual(await snapshot(audience),await snapshot(page));
    await $('[data-control="blank"]').click();
    await audience.waitForFunction(()=>!document.querySelector("#screen [data-object]"),null,{timeout:4000});
    await audience.close();
    await click("exit");
    console.log("Presenter, audience, private notes, matching final shapes and blank screen passed");
    return;
  }
  if(stage==="restart") {
    assert.equal((await page.evaluate(async()=> (await (await fetch("/api/recovery")).json()).data)).length>=2,true);
    await page.locator("#home").waitFor({state:"visible"});           // Home lists what was recovered
    await page.locator("#home").getByRole("button",{name:"Recover",exact:true}).first().click();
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
  await $('.shape-tile[data-shape="rectangle"]').click();             // the shape gallery (Stage 2)
  const object=$("#canvas [data-object]").first();
  await object.dblclick();
  await $("#inlineText").fill("Bon dia\n世界");
  await edit(()=>$("#canvas").click({position:{x:10,y:12}}));
  await page.waitForFunction(()=>document.querySelector("#canvas .slide-text")?.innerText.includes("Bon dia"));
  assert.equal((await state()).slide.elements[0].payload.paragraphs[1].runs[0].text,"\u4e16\u754c");
  await object.click(); await $("#canvas").press("F2");await $("#inlineText").fill("Kept with Escape");
  await $("#inlineText").press("Escape");                       // Escape cancels the session: the words stay as they were
  await $("#inlineText").waitFor({state:"detached"});
  assert.equal((await state()).slide.elements[0].payload.paragraphs[0].runs[0].text,"Bon dia");
  await object.click(); await $("#canvas").press("F2");await $("#inlineText").fill("Kept by leaving");
  await edit(()=>$("#canvas").click({position:{x:10,y:12}}));   // leaving the box commits it as one edit
  assert.equal((await state()).slide.elements[0].payload.paragraphs[0].runs[0].text,"Kept by leaving");
  await edit(()=>click("undo"));
  assert.equal((await state()).slide.elements[0].payload.paragraphs[0].runs[0].text,"Bon dia");
  await object.click();
  console.log("Shape edit, Unicode, Escape and undo passed");
  await click("openTimeline");
  await $("#timeProp").selectOption("rotation");
  await $("#timeValue").fill("3");await $("#timeValue").press("Tab");
  await page.waitForFunction(()=>document.querySelector("#timeHint").textContent.includes("Base editing"));
  await $("#timeKey").fill("360");await edit(()=>click("timeAddProperty"));
  await $(".time-key").first().waitFor();
  await $("#timeProp").selectOption("fill_color");
  await $("#timeKey").fill("#ff0011");await edit(()=>click("timeAddProperty"));
  await page.waitForFunction(()=>document.querySelectorAll(".time-key").length===4);
  await $("#timeValue").fill("1.5");await $("#timeValue").press("Tab");
  await page.waitForFunction(()=>document.querySelector("#canvas [data-object]")?.getAttribute("transform")?.includes("rotate(180)"));
  assert.equal((await state()).slide.elements[0].transform.rotation,0);
  await click("vertices");
  // A track made by a key at 1.5 s starts as the object was and ends at that key, so it has two keys, not a third one back at the start.
  await $("#vertexX").fill("0.12");
  await edit(()=>click("vertexMove"));
  await page.waitForFunction(()=>document.querySelectorAll(".time-key").length===6);
  await click("vertexDone");
  await $("#timeProp").selectOption("rotation");
  await $("#timeKey").fill("145");
  await edit(()=>click("timeAddProperty"));
  await page.waitForFunction(()=>document.querySelectorAll(".time-key").length===7);
  await $("#timeNew").fill("1.2");await edit(()=>click("timeMove"));
  await until(async()=> (await state()).slide.timeline.tracks.find(t=>t.property==="rotation").keyframes[1].offset===.4);
  await edit(()=>click("timeDuplicate"));
  await page.waitForFunction(()=>document.querySelectorAll(".time-key").length===8);
  await edit(()=>click("timeDelete"));
  await page.waitForFunction(()=>document.querySelectorAll(".time-key").length===7);
  await click("timeStop");
  await click("timePlay");
  await page.waitForFunction(()=>Number(document.querySelector("#timeValue").value)>.02);
  const measure=await page.evaluate(()=>new Promise(resolve=>{
    let frames=0, changed=0, previous="", start=performance.now();
    function tick(now){
      const shape=document.querySelector("#canvas [data-object]")?.getAttribute("transform")||"";
      frames++;
      if(shape!==previous)changed++;
      previous=shape;
      if(now-start>=2000)resolve({frames,changed,milliseconds:Math.round(now-start)});
      else requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }));
  assert.ok(measure.changed>1);
  console.log("Editor sample at 1540x1000",JSON.stringify(measure));
  await click("timePause");await click("timeStop");await click("timeClose");
  console.log("Timeline, synchronized colors and rotation, vertex recording and scrubbing passed");
  await click("motionPath");
  await $("#pathShape").selectOption("cubic");
  await $("#pathConstant").check();
  const drag=async(n,x,y)=>{
    const rect=await n.boundingBox();
    await page.mouse.move(rect.x+rect.width/2,rect.y+rect.height/2);
    await page.mouse.down();
    await page.mouse.move(rect.x+rect.width/2+x,rect.y+rect.height/2+y,{steps:10});
    await page.mouse.up();
  };
  await edit(()=>drag(object,105,66));
  const handle=$("#canvas [data-bezier]").first();
  await handle.waitFor();
  await edit(()=>drag(handle,30,-15));
  const pathSpec=(await state()).slide.timeline.tracks.find(t=>t.property==="path_x").motion;
  assert.ok(pathSpec.constant && pathSpec.shape==="cubic" && pathSpec.points[0].handles.length===4);
  await page.keyboard.press("Escape");
  console.log("Numeric retiming, duplicate/delete, cubic path and direct Bezier handle editing passed");
  await $("#zoom").evaluate(el=>{el.value="150";el.dispatchEvent(new Event("input"));});
  await edit(()=>drop(["garden.png"],440,275,true));
  const inserted = await state();
  const b=inserted.slide.elements[1].bounds;
  fs.writeFileSync(path.join(root,"broken.png"),"This is not a PNG.");
  await drop(["broken.png"],300,245);
  await page.waitForFunction(()=>document.querySelector("#status").textContent.includes("broken.png"));
  assert.equal((await state()).revision,inserted.revision);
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
  await $("#assetSearch").fill("roof");
  assert.equal(await $(".asset-thumb").count(),1);
  await $("#assetSearch").fill("");
  await click("assetView");
  assert.equal(await $("#assetList.as-list article").count(),2);
  await click("uploadsClose");
  const downloaded=page.waitForEvent("download");
  await click("saveDeck");await (await downloaded).saveAs(path.join(root,"test.spt"));
  await edit(()=>click("insertText"));
  await $("#inlineText").fill("A growing text box");
  await edit(()=>$("#canvas").click({position:{x:10,y:12}}));
  await until(async()=> (await state()).slide.elements.at(-1)?.payload.paragraphs?.[0]?.runs?.[0]?.text==="A growing text box");
  await edit(()=>click("undo"));
  await edit(()=>click("undo"));
  assert.equal((await state()).slide.elements.length,3);
  await until(()=>page.evaluate(async()=>{const r=(await (await fetch("/api/save",{cache:"no-store"})).json()).data;return r.time>0 && r.revision=== (await (await fetch("/api/document",{cache:"no-store"})).json()).data.revision;}));
  console.log("Zoomed file drop, multi-drop, SDRW previews, undo, deduplication, download and autosave passed");
 } catch(e) {
   if(stage!=="web" && stage!=="show" && page.url().startsWith("http") && !page.url().includes("present.html")) console.log((await state()).slide.timeline.tracks.map(t=>[t.property,t.keyframes.length]));
   console.log(await page.evaluate(()=>[document.querySelector("#canvas [data-object]")?.getAttribute("transform"),document.getElementById("status")?.textContent,document.getElementById("timeHint")?.textContent,document.getElementById("saveState")?.textContent]));
   if (process.env.SPT_SCREENSHOT) await page.screenshot({path:process.env.SPT_SCREENSHOT});
   throw e;
 } finally {
  await browser.close();
  assert.deepEqual(errors,[]);
 }
})().catch(err=>{console.error(err);process.exitCode=1;});
