const STORAGE = "spt.workspace.v1";
const defaults = () => ({ left: { width: 208, open: true }, right: { width: 288, open: true }, sections: {} });
const minWidth = 180, maxWidth = 480;
const clamp = (n, min, max) => Math.min(max, Math.max(min, n));
export function readWorkspace(raw) {
    const clean = defaults();
    if (!raw || typeof raw !== "object")
        return clean;
    const data = raw;
    for (const side of ["left", "right"]) {
        const value = data[side];
        if (value && typeof value.width === "number" && Number.isFinite(value.width))
            clean[side].width = clamp(value.width, minWidth, maxWidth);
        if (value && typeof value.open === "boolean")
            clean[side].open = value.open;
    }
    if (data.sections && typeof data.sections === "object") {
        for (const [id, open] of Object.entries(data.sections))
            if (/^[A-Za-z][A-Za-z0-9_-]{0,80}$/.test(id) && typeof open === "boolean")
                clean.sections[id] = open;
    }
    return clean;
}
export function workspaceTools(panels, inspectorSearch) {
    let prefs = defaults();
    try {
        prefs = readWorkspace(JSON.parse(localStorage.getItem(STORAGE) ?? "null"));
    }
    catch { /* Storage is optional. */ }
    const compact = matchMedia("(max-width: 850px)");
    const grips = {};
    const sides = ["left", "right"];
    const inspector = panels.right.element;
    const sections = [...inspector.querySelectorAll("details.rsec[id]")];
    const initial = new Map(sections.map(s => [s.id, s.open]));
    let resizing = null;
    let restoring = false;
    function save() { try {
        localStorage.setItem(STORAGE, JSON.stringify(prefs));
    }
    catch { /* Workspace remains usable without storage. */ } }
    function limit(side) {
        const other = panels[side === "left" ? "right" : "left"].element;
        const frame = panels[side].element.parentElement?.clientWidth || window.innerWidth;
        const otherWidth = other.dataset["open"] === "true" ? Math.min(prefs[side === "left" ? "right" : "left"].width, maxWidth) : 46;
        return clamp(frame - otherWidth - 260, minWidth, maxWidth);
    }
    function width(side) { return clamp(prefs[side].width, minWidth, compact.matches ? maxWidth : limit(side)); }
    function paint() {
        for (const side of sides) {
            const panel = panels[side].element, grip = grips[side];
            const pixels = width(side);
            panel.style.setProperty("--panel-w", pixels + "px");
            if (grip) {
                grip.hidden = compact.matches || panel.dataset["open"] !== "true";
                grip.setAttribute("aria-valuemin", String(minWidth));
                grip.setAttribute("aria-valuemax", String(limit(side)));
                grip.setAttribute("aria-valuenow", String(Math.round(pixels)));
                grip.setAttribute("aria-valuetext", Math.round(pixels) + " pixels");
            }
        }
    }
    function restore() {
        restoring = true;
        for (const side of sides)
            panels[side].setOpen(!compact.matches && prefs[side].open);
        for (const section of sections)
            section.open = prefs.sections[section.id] ?? initial.get(section.id) ?? false;
        paint();
        queueMicrotask(() => { restoring = false; });
    }
    function setWidth(side, value) { prefs[side].width = clamp(value, minWidth, limit(side)); paint(); }
    for (const side of sides) {
        const panel = panels[side].element;
        const grip = document.createElement("button");
        grip.type = "button";
        grip.className = "workspace-grip";
        grip.setAttribute("role", "separator");
        grip.setAttribute("aria-orientation", "vertical");
        grip.setAttribute("aria-label", "Resize " + (side === "left" ? "slides and templates" : "format and assistant") + " panel");
        grip.title = "Drag or use Left/Right arrows to resize; Home/End for limits";
        grips[side] = grip;
        panel.append(grip);
        const finish = (event, cancel) => {
            if (!resizing || resizing.side !== side || resizing.pointer !== event.pointerId)
                return;
            if (cancel)
                prefs[side].width = resizing.original;
            resizing = null;
            panel.classList.remove("workspace-resizing");
            if (grip.hasPointerCapture(event.pointerId))
                grip.releasePointerCapture(event.pointerId);
            paint();
            save();
        };
        grip.addEventListener("pointerdown", event => {
            if (event.button !== 0 || compact.matches || resizing)
                return;
            event.preventDefault();
            resizing = { side, pointer: event.pointerId, x: event.clientX, original: prefs[side].width, width: width(side) };
            panel.classList.add("workspace-resizing");
            grip.setPointerCapture(event.pointerId);
            grip.focus({ preventScroll: true });
        });
        grip.addEventListener("pointermove", event => {
            if (resizing?.side !== side || resizing.pointer !== event.pointerId)
                return;
            setWidth(side, resizing.width + (event.clientX - resizing.x) * (side === "left" ? 1 : -1));
        });
        grip.addEventListener("pointerup", e => finish(e, false));
        grip.addEventListener("pointercancel", e => finish(e, true));
        grip.addEventListener("lostpointercapture", e => finish(e, true));
        grip.addEventListener("keydown", event => {
            if (event.isComposing || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key))
                return;
            event.preventDefault();
            const direction = (event.key === "ArrowRight" ? 1 : -1) * (side === "left" ? 1 : -1);
            const value = event.key === "Home" ? minWidth : event.key === "End" ? limit(side) : width(side) + direction * (event.shiftKey ? 32 : 16);
            setWidth(side, value);
            save();
        });
        new MutationObserver(() => {
            if (!restoring && !compact.matches) {
                prefs[side].open = panel.dataset["open"] === "true";
                save();
            }
            paint();
        }).observe(panel, { attributes: true, attributeFilter: ["data-open"] });
    }
    for (const section of sections)
        section.addEventListener("toggle", () => {
            if (!restoring) {
                prefs.sections[section.id] = section.open;
                save();
            }
        });
    compact.addEventListener("change", restore);
    window.addEventListener("resize", paint);
    function filter() {
        const query = inspectorSearch.value.trim().toLowerCase();
        for (const section of sections) {
            const words = [...section.querySelectorAll("summary,label,button")].map(e => e.textContent ?? "").join(" ").toLowerCase();
            section.classList.toggle("inspector-filtered", !!query && !words.includes(query));
        }
    }
    inspectorSearch.addEventListener("input", filter);
    function clearFilter() { inspectorSearch.value = ""; filter(); }
    function reset() {
        prefs = defaults();
        clearFilter();
        restore();
        save();
    }
    restore();
    return { reset, clearFilter };
}
