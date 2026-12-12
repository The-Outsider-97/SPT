/** What the two on-slide tools (cropping and motion paths) share: the instruction bar above the slide, an overlay drawn in
 *  an object's own coordinates, and taking over the mouse and keys while they are open. */
import { h, replace } from "./kit.js";
const bar = () => document.getElementById("modeBar");
export function modeBar(text, ...actions) {
    replace(bar(), h("span", { class: "grow", text }), ...actions);
    bar().hidden = false;
}
export function closeModeBar() {
    bar().hidden = true;
    replace(bar());
}
export const modeButton = (text, run, primary = false) => h("button", { class: primary ? "btn small primary" : "btn small", type: "button", text, on: { click: run } });
/** The pointer in the overlay's own coordinates, and the size there of one screen pixel. */
export function localPoint(layer, e) {
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(layer.getScreenCTM().inverse());
    return { x: p.x, y: p.y };
}
export function pixel(node) {
    const m = node.getScreenCTM();
    return m && m.a ? 1 / Math.hypot(m.a, m.b) : 1;
}
/** While `open()` is true the slide's usual handlers do not see the pointer or the keys. */
export function takeOver(surface, open, events) {
    const only = (run) => (e) => {
        if (!open())
            return;
        e.preventDefault();
        e.stopImmediatePropagation();
        run(e);
    };
    surface.addEventListener("pointerdown", only((e) => { if (e.button === 0)
        events.down(e); }), true);
    surface.addEventListener("pointermove", only(events.move), true);
    surface.addEventListener("pointerup", only(events.up), true);
    surface.addEventListener("pointercancel", only(events.up), true);
    surface.addEventListener("dblclick", only(() => { }), true);
    surface.addEventListener("contextmenu", only(() => { }), true);
    window.addEventListener("keydown", (e) => {
        if (!open() || e.target.closest("input, textarea, select, dialog, .menu"))
            return;
        events.key(e);
    }, true);
}
