import { changeCamera } from "./model3d.js";
/** The show inside an exported web page. It draws with the editor's own scene and transition code; the movement was
 *  sampled when the page was made, so nothing here needs the deck format or a server. */
import { s } from "./kit.js";
import { frameReader, draw, guardShowPointer, slidePlane, layerPlane, replaceShowFrame, setAssetSource, SLIDE_CSS } from "./scene.js";
import { transitionFrame } from "./transitions.js";
import { initial, plan, bindScene, dispatch } from "./interaction-runtime.js";
const $ = (id) => document.getElementById(id);
const deck = JSON.parse($("show").textContent);
const screen = $("screen");
setAssetSource((id) => deck.assets[id] ?? "");
document.head.append(Object.assign(document.createElement("style"), { textContent: SLIDE_CSS }));
let page = deck.slides.findIndex((p) => !p.hidden);
if (page < 0)
    page = 0;
let part = 0;
let ended = false;
let muted = false;
let started = false;
let dynamicStart = performance.now(), slideStart = dynamicStart;
const modelViews = new Map();
const modelRuntime = {
    time: (_, persistent) => (performance.now() - (persistent ? dynamicStart : slideStart)) / 1000,
    view: id => modelViews.get(id),
    change: (id, gesture) => {
        const config = deck.slides[page].scene.commands.find(c => c.id === id)?.payload.view?.dynamic3d;
        if (!config || !started || ended)
            return;
        modelViews.set(id, changeCamera(modelViews.get(id) ?? config, gesture, config));
    },
    active: () => started && !ended,
    reduced: () => matchMedia("(prefers-reduced-motion: reduce)").matches,
};
let animation = 0;
let routeStart = 0;
let timers = [];
let playing = [];
let music = null;
const history = [];
let paintVersion = 0;
const variables = deck.variables ?? [], bindings = deck.bindings ?? [];
let values = initial(variables), feedback = "";
let completedCue = 0;
let cueDeadline = Infinity;
function automatic(event) {
    const actions = deck.slides[page].automatic ?? [];
    if (!actions.some(a => a.trigger === event))
        return;
    try {
        const result = dispatch(actions, variables, values, feedback, bindings, event);
        values = result.values;
        feedback = result.feedback;
        setFeedback(feedback);
    }
    catch (e) {
        // Standalone shows have no presenter window. Keep details local and show a safe message.
        console.warn("SPT automatic interaction:", e);
        setFeedback("Automatic interaction failed. You can continue or go back.");
    }
}
function syncCue(now = performance.now()) {
    if (ended || part <= completedCue || now < cueDeadline)
        return false;
    completedCue = part;
    automatic("cue_complete");
    return true;
}
let lastPaint;
const setFeedback = (message) => { $("interactionFeedback").textContent = message; };
const HISTORY_LIMIT = 1024; // same bound as native SlideShow
/** The scene as it is after `index` samples of a segment. */
function sceneAt(of, segment, index) {
    const frames = of.segments[segment].frames;
    let at = Math.min(index, frames.length - 1);
    while (at > 0 && !frames[at])
        at--;
    const known = new Map(of.scene.commands.map((c) => [c.id, c]));
    const commands = (frames[at] ?? []).map((p) => ({ ...known.get(p.id), reveal: undefined, ...p }));
    return { ...of.scene, commands };
}
const settled = (of, segment) => sceneAt(of, segment, Number.MAX_SAFE_INTEGER);
function hush() {
    cancelAnimationFrame(animation);
    timers.forEach((t) => window.clearTimeout(t));
    timers = [];
    playing.forEach((a) => a.pause());
    playing = [];
}
function sound(asset, volume, after) {
    timers.push(window.setTimeout(() => {
        if (muted || !deck.assets[asset])
            return;
        const audio = new Audio(deck.assets[asset]);
        audio.volume = volume;
        playing.push(audio);
        void audio.play().catch(() => { });
    }, after * 1000));
}
let displayedScene;
const activateLayer = (id) => { if (displayedScene)
    follow(id, displayedScene); };
function paint(scene, outgoing, progress = 1) {
    lastPaint = { scene, outgoing, progress };
    // Route samples may contain departing content; overlays follow the current visit.
    scene = { ...scene, commands: [...scene.commands.filter(c => !c.superimposed), ...deck.slides[page].scene.commands.filter(c => c.superimposed)] };
    scene = bindScene(scene, values);
    displayedScene = scene;
    const { width: w, height: h } = scene.canvas;
    const box = `0 0 ${w} ${h}`;
    screen.setAttribute("viewBox", box);
    const version = ++paintVersion;
    const incoming = draw(slidePlane(scene), started && !ended ? { model: modelRuntime, activate: (id) => {
            if (version === paintVersion)
                follow(id, scene);
        } } : {});
    const contents = s("svg", { attrs: { x: 0, y: 0, width: w, height: h, viewBox: box, overflow: "hidden" } });
    const { kind, direction } = deck.slides[page].transition;
    contents.append(...(outgoing && progress < 1 ? transitionFrame(incoming, draw(slidePlane(outgoing)), kind, direction || "left", progress, w, h) : [incoming]));
    const overlays = layerPlane(screen, scene, started && !ended ? activateLayer : undefined, started && !ended ? modelRuntime : undefined);
    replaceShowFrame(screen, contents, ...(overlays ? [overlays] : []));
}
/** Run the current segment from its start; `outgoing` is the slide being left, while its transition lasts. */
function run(outgoing, route) {
    hush();
    ended = false;
    const of = deck.slides[page], segment = of.segments[part], entry = of.transition;
    if (part === 0 && entry.sound)
        sound(entry.sound.asset_id, entry.sound.volume, 0);
    for (const cue of segment.sounds)
        sound(cue.asset, cue.volume, cue.at);
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const step = segment.step || deck.step;
    const moving = !reduce && outgoing && entry.kind !== "cut" ? entry.duration : 0;
    const read = outgoing && route ? frameReader(outgoing, of.scene) : undefined;
    const length = Math.max(moving, reduce ? 0 : (segment.frames.length - 1) * step);
    const began = performance.now();
    const cueLength = reduce ? (segment.reduced_duration ?? 0) : (segment.duration ?? (segment.frames.length - 1) * step);
    cueDeadline = began + cueLength * 1000;
    routeStart = route && moving ? began : 0;
    let last = -1, painted = 0;
    const tick = (now) => {
        const seconds = Math.max(0, (now - began) / 1000), index = reduce ? segment.frames.length - 1 : Math.floor(seconds / step);
        const cueChanged = syncCue(now);
        if (index !== last || seconds < moving || cueChanged) {
            if (seconds < moving && read && route) {
                const sample = Math.max(0, Math.round(seconds / moving * (route.length - 1)));
                if (sample !== painted)
                    paint(read(route[sample]));
                painted = sample;
            }
            else {
                paint(sceneAt(of, part, index), seconds < moving ? outgoing : undefined, moving ? seconds / moving : 1);
                last = index;
            }
        }
        if (seconds <= Math.max(length, cueLength))
            animation = requestAnimationFrame(tick);
        else
            paint(settled(of, part));
    };
    if (moving && read && route)
        paint(read(route[0]));
    else
        paint(sceneAt(of, part, reduce ? segment.frames.length - 1 : 0), outgoing, moving ? 0 : 1);
    if (Math.max(length, cueLength) === 0) {
        syncCue(began);
        paint(settled(of, part));
    }
    else
        animation = requestAnimationFrame(tick);
    $("where").textContent = `${page + 1} / ${deck.slides.length}`;
}
function visit(target) {
    automatic("slide_leave");
    const outgoing = bindScene(settled(deck.slides[page], part), values);
    const route = deck.slides[page].segments[part].routes?.[deck.slides[target].id];
    history.push([page, part]);
    if (history.length > HISTORY_LIMIT)
        history.shift();
    page = target;
    slideStart = performance.now();
    part = completedCue = 0;
    automatic("slide_enter");
    run(outgoing, route);
}
function next() {
    if (!started)
        return start();
    if (ended)
        return;
    syncCue();
    if (part + 1 < deck.slides[page].segments.length) {
        part++;
        return run();
    }
    const target = deck.slides.findIndex((p, i) => i > page && !p.hidden);
    if (target >= 0)
        return visit(target);
    automatic("slide_leave");
    ended = true;
    setFeedback("");
    ++paintVersion;
    hush();
    music?.pause();
    replaceShowFrame(screen);
    $("where").textContent = "End of presentation";
}
function back(returnVisit = false) {
    if (!started)
        return;
    syncCue();
    const departing = deck.slides[page];
    let reverse = false;
    if (ended) {
        ended = false;
        completedCue = part;
        automatic("slide_enter");
    }
    else if (!returnVisit && part > 0) {
        part--;
        completedCue = part;
    }
    else if (history.length) {
        automatic("slide_leave");
        [page, part] = history.pop();
        slideStart = performance.now();
        completedCue = part;
        automatic("slide_enter");
        reverse = true;
    }
    else {
        if (returnVisit)
            $("where").textContent = "There is no previous slide visit to return to.";
        return;
    }
    hush();
    setFeedback(feedback);
    if (!muted)
        void music?.play().catch(() => { });
    const previous = deck.slides[page];
    const frames = previous.segments[part].routes?.[departing.id];
    if (reverse && frames && departing.transition.duration && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
        const read = frameReader(previous.scene, departing.scene), now = performance.now();
        const start = routeStart ? now - Math.max(0, departing.transition.duration * 1000 - (now - routeStart)) : now;
        let last = -1;
        routeStart = 0;
        const tick = (now) => {
            const p = Math.max(0, (now - start) / (1000 * departing.transition.duration));
            if (p >= 1) {
                paint(settled(previous, part));
                return;
            }
            const sample = Math.round((1 - p) * (frames.length - 1));
            if (sample !== last)
                paint(read(frames[sample]));
            last = sample;
            animation = requestAnimationFrame(tick);
        };
        tick(now);
    }
    else
        paint(settled(previous, part));
    $("where").textContent = `${page + 1} / ${deck.slides.length}`;
}
function follow(id, displayed) {
    if (!started || ended)
        return;
    if (syncCue() && lastPaint)
        paint(lastPaint.scene, lastPaint.outgoing, lastPaint.progress);
    const command = bindScene(displayed, values).commands.find((c) => c.id === id && c.action && (c.style.opacity ?? 1) > 0);
    // A morph sample can contain outgoing objects. Only actions belonging to
    // the current authored slide may navigate from it.
    const authored = deck.slides[page].scene.commands.find((c) => c.id === id);
    if (!command?.action || !authored?.action || command.action.kind !== authored.action.kind || command.action.slide_id !== authored.action.slide_id)
        return;
    if (authored.action.kind === "sequence") {
        if (authored.action.trigger !== "activate")
            return;
        try {
            const result = plan(authored.action, variables, values, feedback, bindings, history.length > 0, part + 1 < deck.slides[page].segments.length);
            const terminal = result.terminal;
            const target = terminal?.op === "navigate" ? deck.slides.findIndex(p => p.id === terminal.slide_id) : -1;
            if (terminal?.op === "navigate" && target < 0)
                throw Error("Interaction refers to a missing slide.");
            const watched = dispatch(deck.slides[page].automatic ?? [], variables, result.values, result.feedback, bindings, "variable_change", values);
            values = watched.values;
            feedback = watched.feedback;
            setFeedback(feedback);
            if (terminal?.op === "navigate")
                visit(target);
            else if (terminal?.op === "return")
                back(true);
            else if (terminal?.op === "cue")
                next();
            else if (lastPaint)
                paint(lastPaint.scene, lastPaint.outgoing, lastPaint.progress);
        }
        catch (e) {
            setFeedback(e instanceof Error ? e.message : String(e));
        }
        return;
    }
    if (command.action.kind === "return")
        return back(true);
    const target = deck.slides.findIndex((p) => p.id === command.action.slide_id);
    if (target >= 0)
        visit(target);
}
function start() {
    if (started)
        return;
    started = true;
    dynamicStart = slideStart = performance.now();
    modelViews.clear();
    $("start").hidden = true;
    if (deck.music && deck.assets[deck.music.asset_id]) {
        music = new Audio(deck.assets[deck.music.asset_id]);
        music.loop = deck.music.loop;
        music.volume = deck.music.volume;
        if (!muted)
            void music.play().catch(() => { });
    }
    automatic("slide_enter");
    run();
    screen.focus();
}
paint(sceneAt(deck.slides[page], 0, 0));
$("start").onclick = (e) => { e.stopPropagation(); start(); };
guardShowPointer(screen);
screen.addEventListener("click", () => next());
$("next").onclick = () => next();
$("back").onclick = () => back();
$("full").onclick = () => void (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()).catch(() => { });
$("sound").onclick = () => {
    muted = !muted;
    $("sound").setAttribute("aria-pressed", String(!muted));
    $("sound").textContent = muted ? "Sound off" : "Sound";
    if (muted) {
        playing.forEach((a) => a.pause());
        music?.pause();
    }
    else if (!ended)
        void music?.play().catch(() => { });
};
const KEYS = {
    arrowright: next, arrowdown: next, pagedown: next, " ": next, n: next, enter: next,
    arrowleft: back, arrowup: back, pageup: back, backspace: back, p: back,
};
document.addEventListener("keydown", (e) => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.repeat)
        return;
    if (e.target.closest("button,.show-link") && [" ", "Enter"].includes(e.key))
        return;
    const action = KEYS[e.key.toLowerCase()];
    if (action) {
        e.preventDefault();
        action();
    }
});
