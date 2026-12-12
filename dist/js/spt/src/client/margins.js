/** Margin lines, as in SLAI Writer: dashed lines on the slide that can be dragged, with the distance shown beside them.
 *  They are kept in the presentation, apply to every slide, and never appear in a show or an export. */
import { s } from "./kit.js";
import { localPoint, pixel } from "./mode.js";
import { REACH } from "./snap.js";
const NAMES = { top: "Top margin", right: "Right margin", bottom: "Bottom margin", left: "Left margin" };
const SIDES = Object.keys(NAMES);
const upright = (side) => side === "left" || side === "right";
const OPPOSITE = { top: "bottom", bottom: "top", left: "right", right: "left" };
export function marginLines(editor) {
    const surface = editor.surface;
    const $ = (id) => document.getElementById(id);
    let drag = null;
    const current = () => editor.model.margins;
    const size = (side) => editor.model.scene.canvas[upright(side) ? "width" : "height"];
    /** Where the line of a margin of `value` points is drawn. */
    const at = (side, value) => (side === "left" || side === "top" ? value : size(side) - value);
    function save(next) {
        return editor.edit([{ op: "set_margins", margins: next }]);
    }
    /** Draw the lines. Called after every redraw of the slide. */
    function paint() {
        surface.querySelector(":scope > .margin-layer")?.remove();
        const margins = current();
        if (!margins?.visible)
            return;
        const { width, height } = editor.model.scene.canvas;
        const layer = s("g", { class: "margin-layer" }, ...SIDES.map((side) => {
            const p = at(side, drag?.side === side ? drag.value : margins[side]);
            return s("line", { class: "margin-line", attrs: { "data-margin": side, ...(upright(side) ? { x1: p, x2: p, y1: 0, y2: height } : { x1: 0, x2: width, y1: p, y2: p }) } });
        }));
        surface.append(layer);
    }
    function readout(side, value, e) {
        surface.querySelector(":scope > .margin-readout")?.remove();
        const unit = pixel(surface), p = localPoint(surface, e), { width, height } = editor.model.scene.canvas;
        const label = `${NAMES[side]} ${Number(value.toFixed(1))} pt`, wide = (label.length * 6.6 + 14) * unit, tall = 20 * unit;
        const x = Math.min(width - wide, Math.max(0, upright(side) ? at(side, value) + 6 * unit : p.x + 12 * unit));
        const y = Math.min(height - tall, Math.max(0, upright(side) ? p.y - tall : at(side, value) + 6 * unit));
        surface.append(s("g", { class: "margin-readout" }, s("rect", { attrs: { x, y, width: wide, height: tall, rx: 6 * unit } }), s("text", { text: label, attrs: { x: x + wide / 2, y: y + tall / 2, "font-size": 11 * unit } })));
    }
    const clearReadout = () => surface.querySelector(":scope > .margin-readout")?.remove();
    /** The line under the pointer, if any; objects and handles come before lines. */
    function near(e) {
        const margins = current();
        if (!margins?.visible || e.target.closest("[data-object], [data-handle]"))
            return null;
        const p = localPoint(surface, e), reach = REACH * pixel(surface);
        let best = null, closest = reach;
        for (const side of SIDES) {
            const d = Math.abs((upright(side) ? p.x : p.y) - at(side, margins[side]));
            if (d <= closest)
                [best, closest] = [side, d];
        }
        return best;
    }
    /** Start dragging the line under the pointer. False if there is none. */
    function grab(e) {
        const side = near(e), margins = current();
        if (!side || !margins)
            return false;
        e.preventDefault();
        drag = { pointer: e.pointerId, side, value: margins[side] };
        surface.setPointerCapture(e.pointerId);
        readout(side, drag.value, e);
        return true;
    }
    surface.addEventListener("pointermove", (e) => {
        if (!drag) {
            const side = e.buttons ? null : near(e);
            surface.style.cursor = side ? (upright(side) ? "col-resize" : "row-resize") : "";
            const margins = current();
            if (side && margins)
                readout(side, margins[side], e);
            else
                clearReadout();
            return;
        }
        if (drag.pointer !== e.pointerId)
            return;
        const p = localPoint(surface, e), margins = current();
        const place = upright(drag.side) ? p.x : p.y;
        const raw = drag.side === "left" || drag.side === "top" ? place : size(drag.side) - place;
        // A line may not cross the one opposite.
        drag.value = Math.min(size(drag.side) - margins[OPPOSITE[drag.side]] - 8, Math.max(0, Math.round(raw)));
        paint();
        readout(drag.side, drag.value, e);
    });
    surface.addEventListener("pointerup", (e) => {
        if (!drag || drag.pointer !== e.pointerId)
            return;
        const { side, value } = drag, margins = current();
        drag = null;
        clearReadout();
        if (value !== margins[side])
            void save({ ...margins, [side]: value });
    });
    surface.addEventListener("pointercancel", () => { drag = null; clearReadout(); paint(); });
    surface.addEventListener("pointerleave", () => { if (!drag)
        clearReadout(); });
    /** Show the stored values in the ribbon. */
    function render() {
        const margins = current();
        $("marginsOn").checked = Boolean(margins?.visible);
        for (const side of SIDES) {
            const field = $("margin-" + side);
            field.disabled = !margins?.visible;
            if (document.activeElement !== field)
                field.value = margins ? String(Number(margins[side].toFixed(1))) : "";
        }
    }
    function setUp() {
        $("marginsOn").onchange = () => {
            const { width, height } = editor.model.scene.canvas, usual = Math.round(Math.min(width, height) / 15);
            const kept = current() ?? { top: usual, right: usual, bottom: usual, left: usual, visible: false };
            void save({ ...kept, visible: $("marginsOn").checked });
        };
        for (const side of SIDES) {
            const field = $("margin-" + side);
            field.onchange = () => {
                const margins = current(), value = field.valueAsNumber;
                if (!margins)
                    return;
                if (!(value >= 0 && value < size(side) - margins[OPPOSITE[side]])) {
                    field.value = String(margins[side]);
                    return editor.message(`${NAMES[side]}: enter 0 or more, and leave room on the slide.`, true);
                }
                void save({ ...margins, [side]: value });
            };
        }
    }
    return { setUp, render, paint, grab };
}
