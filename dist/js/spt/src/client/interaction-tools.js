/** The interaction workspace uses the shared dialogs and native edit queue. No author-entered script or JSON executes. */
import { h, s, labelled, openDialog, confirmDialog } from "./kit.js";
import { draw, replaceShowFrame } from "./scene.js";
const control = (options, value) => {
    const el = h("select", {}, options.map(([key, label]) => h("option", { value: key, text: label })));
    el.value = value;
    return el;
};
const button = (text, run) => h("button", { type: "button", class: "btn small", text, on: { click: run } });
const note = (text) => h("p", { class: "muted", text });
const types = [["number", "Number"], ["boolean", "Boolean"], ["string", "Text"]];
const ops = [["add", "Add"], ["subtract", "Subtract"], ["multiply", "Multiply"], ["divide", "Divide"], ["eq", "Equals"], ["ne", "Not equal"], ["lt", "Less than"], ["le", "At most"], ["gt", "Greater than"], ["ge", "At least"], ["and", "And"], ["or", "Or"], ["not", "Not"]];
function literal(kind, seed) {
    if (kind === "boolean") {
        const el = control([["false", "False"], ["true", "True"]], seed === true ? "true" : "false");
        return { el, read: () => el.value === "true" };
    }
    const el = h("input", { type: kind === "number" ? "number" : "text", value: String(seed), step: "any", attrs: { maxlength: 1024 } });
    return { el, read: () => {
            if (kind === "string")
                return el.value;
            if (!Number.isFinite(el.valueAsNumber))
                throw Error("Enter a finite number.");
            return el.valueAsNumber;
        } };
}
function expression(seed, vars, depth = 1) {
    const kind = "literal" in seed ? "literal:" + typeof seed.literal : "var" in seed ? "var" : seed.op;
    const options = [...types.map(([k, n]) => ["literal:" + k, n + " constant"]), ["var", "Variable"], ...(depth < 12 ? ops : [])];
    const choice = control(options, kind), body = h("div", { class: "interaction-expression" }), el = h("div", { class: "interaction-expression" }, labelled("Expression", choice), body);
    let read;
    function show(value) {
        if (choice.value.startsWith("literal:")) {
            const t = choice.value.slice(8);
            const fallback = t === "number" ? 0 : t === "boolean" ? false : "";
            const c = literal(t, value && "literal" in value && typeof value.literal === t ? value.literal : fallback);
            body.replaceChildren(labelled("Value", c.el));
            read = () => ({ literal: c.read() });
        }
        else if (choice.value === "var") {
            const pick = control(vars.map(v => [v.id, v.name + " (" + v.type + ")"]), value && "var" in value ? value.var : vars[0]?.id ?? "");
            body.replaceChildren(labelled("Variable", pick));
            read = () => { if (!pick.value)
                throw Error("Create or select a variable."); return { var: pick.value }; };
        }
        else {
            const op = choice.value, count = op === "not" ? 1 : 2;
            if (depth >= 12)
                throw Error("Expression is too deeply nested.");
            const children = Array.from({ length: count }, (_, i) => expression(value && "args" in value && value.op === op ? value.args[i] : { literal: ["and", "or", "not"].includes(op) ? false : 0 }, vars, depth + 1));
            body.replaceChildren(...children.map((c, i) => h("fieldset", { class: "interaction-node" }, h("legend", { text: "Operand " + (i + 1) }), c.el)));
            read = () => ({ op, args: children.map(c => c.read()) });
        }
    }
    show(seed);
    choice.onchange = () => show(undefined);
    return { el, read: () => read() };
}
async function variableDialog(seed, earlier, datasets) {
    const name = h("input", { value: seed.name, attrs: { maxlength: 80 } }), kind = control(types, seed.type);
    const mode = control([["default", "Mutable · default value"], ["derived", "Derived · read only"], ["source", "Shared dataset cell · read only"]], seed.source ? "source" : seed.derived ? "derived" : "default");
    const min = h("input", { type: "number", step: "any", value: seed.min === undefined ? "" : String(seed.min) });
    const max = h("input", { type: "number", step: "any", value: seed.max === undefined ? "" : String(seed.max) });
    const bounds = h("div", { class: "field-row" }, labelled("Minimum (optional)", min), labelled("Maximum (optional)", max));
    const body = h("div");
    let read;
    function refresh(keep = false) {
        const t = kind.value;
        bounds.hidden = t !== "number";
        if (mode.value === "source") {
            const dataset = control(datasets.map(d => [d.id, d.name]), keep && seed.source ? seed.source.dataset : datasets[0]?.id ?? "");
            const column = control([], ""), row = h("input", { type: "number", min: 1, step: 1, value: String(keep && seed.source ? seed.source.row + 1 : 1) });
            function columns(remember = false) {
                const d = datasets.find(d => d.id === dataset.value);
                column.replaceChildren(...(d?.columns ?? []).map(c => h("option", { value: c.key, text: c.name + " (" + c.type + ")" })));
                if (remember && seed.source)
                    column.value = seed.source.column;
                row.max = String(d?.rows ?? 0);
            }
            columns(keep);
            dataset.onchange = () => columns();
            body.replaceChildren(labelled("Dataset", dataset), labelled("Column", column), labelled("Row number (one-based)", row));
            read = () => { if (!dataset.value || !column.value || !Number.isInteger(row.valueAsNumber) || row.valueAsNumber < 1)
                throw Error("Select an existing dataset cell."); return { source: { dataset: dataset.value, column: column.value, row: row.valueAsNumber - 1 } }; };
        }
        else if (mode.value === "derived") {
            const e = expression(keep && seed.derived ? seed.derived : { literal: t === "number" ? 0 : t === "boolean" ? false : "" }, earlier);
            body.replaceChildren(e.el);
            read = () => ({ derived: e.read() });
        }
        else {
            const e = literal(t, keep && seed.default !== undefined && typeof seed.default === t ? seed.default : t === "number" ? 0 : t === "boolean" ? false : "");
            body.replaceChildren(labelled("Initial value", e.el));
            read = () => ({ default: e.read() });
        }
    }
    refresh(true);
    kind.onchange = () => refresh();
    mode.onchange = () => refresh();
    return openDialog({ title: "Session variable", body: [labelled("Name", name), labelled("Type", kind), labelled("Value source", mode), bounds, body, note("Derived expressions may refer only to earlier variables. Values reset on starting a new show.")],
        actions: [{ label: "Keep variable", kind: "primary", run: async () => {
                    if (!name.value.trim())
                        throw Error("Enter a variable name.");
                    const v = { id: seed.id, name: name.value.trim(), type: kind.value, ...read() };
                    if (v.type === "number") {
                        if (min.value !== "")
                            v.min = min.valueAsNumber;
                        if (max.value !== "")
                            v.max = max.valueAsNumber;
                    }
                    return v;
                } }] }).result;
}
function stepsEditor(seed, vars, slides) {
    const list = h("div", { class: "interaction-list" }), rows = [];
    const options = [["set", "Set variable"], ["feedback", "Show feedback"], ["dismiss_feedback", "Dismiss feedback"], ["navigate", "Go to slide"], ["return", "Return to previous visit"], ["cue", "Advance one cue"]];
    function row(step) {
        const op = control(options, step.op), body = h("div"), el = h("div", { class: "interaction-node" }, labelled("Action", op), body);
        let read;
        function refresh(keep = false) {
            if (op.value === "set") {
                const mutable = vars.filter(v => !v.derived && !v.source), variable = control(mutable.map(v => [v.id, v.name]), keep && step.op === "set" ? step.variable : mutable[0]?.id ?? "");
                const e = expression(keep && step.op === "set" ? step.value : { literal: 0 }, vars);
                body.replaceChildren(labelled("Set", variable), e.el);
                read = () => { if (!variable.value)
                    throw Error("Choose a mutable variable."); return { op: "set", variable: variable.value, value: e.read() }; };
            }
            else if (op.value === "feedback") {
                const e = expression(keep && step.op === "feedback" ? step.value : { literal: "Feedback" }, vars);
                body.replaceChildren(e.el);
                read = () => ({ op: "feedback", value: e.read() });
            }
            else if (op.value === "navigate") {
                const target = control(slides, keep && step.op === "navigate" ? step.slide_id : slides[0]?.[0] ?? "");
                body.replaceChildren(labelled("Destination", target));
                read = () => ({ op: "navigate", slide_id: target.value });
            }
            else {
                body.replaceChildren();
                read = () => ({ op: op.value });
            }
        }
        refresh(true);
        op.onchange = () => refresh();
        return { el, read: () => read() };
    }
    function render() {
        list.replaceChildren(...rows.map((r, i) => {
            const move = (delta) => { const j = i + delta; if (j < 0 || j >= rows.length)
                return; [rows[i], rows[j]] = [rows[j], rows[i]]; render(); };
            return h("div", { class: "interaction-step" }, h("div", { class: "row" }, h("strong", { text: "Step " + (i + 1) }), button("Up", () => move(-1)), button("Down", () => move(1)), button("Remove", () => { rows.splice(i, 1); render(); })), r.el);
        }), button("Add step", () => { if (rows.length >= 16)
            return; rows.push(row({ op: "feedback", value: { literal: "Feedback" } })); render(); }));
    }
    rows.push(...seed.map(row));
    render();
    return { el: list, read: () => rows.map(r => r.read()) };
}
export function interactionTools(editor, previewSlide, reviewDeck) {
    const version = () => editor.version();
    const current = (v) => editor.model.generation === v.generation && editor.model.revision === v.revision;
    const records = () => structuredClone(editor.model.session_variables ?? []);
    const slides = () => editor.model.slides.map((s, i) => [s.id, String(i + 1) + " · " + s.title + (s.hidden ? " (hidden)" : "")]);
    async function commit(v, operations) {
        if (!current(v))
            throw Error("The presentation changed. Reopen this workspace.");
        await editor.api.post("/interaction/validate", { ...v, operations });
        let sent = false;
        await editor.edit(() => { if (!current(v))
            throw Error("The presentation changed. Reopen this workspace."); sent = true; return operations; });
        if (!sent || editor.model.generation !== v.generation || editor.model.revision <= v.revision)
            throw Error("The interaction edit was not committed. Check the editor status.");
        return true;
    }
    async function variables() {
        await editor.edit();
        const v = version(), items = records(), graph = await editor.api.get("/interaction/graph", v), datasets = (await editor.api.get("/smart/datasets")).datasets, list = h("div", { class: "interaction-list" });
        if (!current(v))
            throw Error("The presentation changed.");
        const names = new Map(slides());
        function render() {
            list.replaceChildren(...items.map((item, i) => h("div", { class: "interaction-node" }, h("strong", { text: item.name + " · " + item.type + (item.source ? " · dataset cell" : item.derived ? " · derived" : "") }), note((graph.usage[item.id]?.count ?? 0) + " authored uses at opening"), graph.usage[item.id]?.items.length ? h("details", {}, h("summary", { text: "Show references" }), ...graph.usage[item.id].items.map(use => note(use.kind + " · " + (use.slide ? names.get(use.slide) ?? use.slide : items.find(v => v.id === use.variable)?.name ?? use.variable ?? "Variable") + (use.object ? " · Object " + use.object : ""))), graph.usage[item.id].count > graph.usage[item.id].items.length ? note("First " + graph.usage[item.id].items.length + " references shown.") : null) : null, h("div", { class: "row" }, button("Edit", () => { void variableDialog(item, items.slice(0, i), datasets).then(r => { if (r) {
                items[i] = r;
                render();
            } }); }), button("Up", () => { if (i > 0) {
                [items[i - 1], items[i]] = [items[i], items[i - 1]];
                render();
            } }), button("Down", () => { if (i + 1 < items.length) {
                [items[i + 1], items[i]] = [items[i], items[i + 1]];
                render();
            } }), button("Remove", () => { items.splice(i, 1); render(); })))), button("Add variable", () => { if (items.length < 64)
                void variableDialog({ id: crypto.randomUUID(), name: "", type: "number", default: 0 }, items, datasets).then(r => { if (r) {
                    items.push(r);
                    render();
                } }); }));
        }
        render();
        openDialog({ title: "Session variables", size: "wide", body: [note("One show-local scope. Reorder definitions before referencing them. Native validation refuses dangling references."), list],
            actions: [{ label: "Validate and apply", kind: "primary", run: () => commit(v, [{ op: "set_session_variables", variables: items }]) }] });
    }
    async function action() {
        await editor.edit();
        const selected = editor.chosen(), item = selected[0];
        if (selected.length !== 1 || !item || item.locked || item.kind === "group" || item.placeholder)
            throw Error("Select an unlocked ordinary object.");
        const v = version(), vars = records(), choices = slides(), existing = item.action;
        const seq = existing?.kind === "sequence" ? existing : undefined;
        const start = seq?.steps ?? (existing?.kind === "return" ? [{ op: "return" }] : existing?.slide_id ? [{ op: "navigate", slide_id: existing.slide_id }] : [{ op: "feedback", value: { literal: "Feedback" } }]);
        const enabled = h("input", { type: "checkbox", checked: Boolean(existing) });
        const trigger = control([["activate", "Pointer or keyboard"], ["slide_enter", "On slide entry"], ["slide_leave", "On slide departure"], ["cue_complete", "On completed cue"], ["variable_change", "On variable change"]], seq?.trigger ?? "activate");
        const watch = control(vars.map(v => [v.id, v.name]), seq?.watch ?? vars[0]?.id ?? "");
        const watched = labelled("Watched variable", watch);
        const conditional = h("input", { type: "checkbox", checked: Boolean(seq?.condition) });
        const alternate = h("input", { type: "checkbox", checked: Boolean(seq?.else_steps) });
        const test = expression(seq?.condition ?? { literal: true }, vars), yes = stepsEditor(start, vars, choices), no = stepsEditor(seq?.else_steps ?? [{ op: "feedback", value: { literal: "Condition not met" } }], vars, choices);
        const elsePanel = h("div", {}, no.el), conditionPanel = h("div", {}, test.el, h("label", {}, alternate, " Otherwise run"), elsePanel);
        const actionPanel = h("div", {}, labelled("Trigger", trigger), watched, h("label", {}, conditional, " Conditional action"), conditionPanel, h("h3", { text: "Ordered steps (when true)" }), yes.el);
        const binding = item.session_binding ?? {}, canText = ["shape", "text"].includes(item.kind) && item.payload.paragraphs?.length === 1 && item.payload.paragraphs[0].runs?.length === 1;
        const bindText = h("input", { type: "checkbox", checked: Boolean(binding.text), disabled: !canText }), bindVisible = h("input", { type: "checkbox", checked: Boolean(binding.visible) });
        const te = expression(binding.text ?? { literal: "" }, vars), ve = expression(binding.visible ?? { literal: true }, vars);
        function refresh() { watched.hidden = trigger.value !== "variable_change"; actionPanel.hidden = !enabled.checked; conditionPanel.hidden = !conditional.checked; elsePanel.hidden = !alternate.checked; te.el.hidden = !bindText.checked; ve.el.hidden = !bindVisible.checked; }
        for (const c of [enabled, conditional, alternate, bindText, bindVisible, trigger])
            c.onchange = refresh;
        refresh();
        openDialog({ title: "Interaction · " + item.name, size: "wide", body: [note("Choose a pointer, slide, cue or variable event. Automatic rules can set variables or feedback, even if their object is hidden. Navigation, return and cue advancement are reserved for manual activation. Changes apply as one transaction."),
                h("label", {}, enabled, " Enable ordered action"), actionPanel, h("h3", { text: "Reactive bindings" }), h("label", {}, bindText, " Replace single-run display text"), te.el,
                h("label", {}, bindVisible, " Gate visibility"), ve.el, note("The authored text remains the static fallback. Visibility cannot reveal an object hidden by authored or animated visibility.")],
            actions: [{ label: "Validate and apply", kind: "primary", run: async () => {
                        if (enabled.checked && trigger.value === "variable_change" && !watch.value)
                            throw Error("Choose a watched session variable.");
                        const a = enabled.checked ? { kind: "sequence", trigger: trigger.value, ...(trigger.value === "variable_change" ? { watch: watch.value } : {}), steps: yes.read(), ...(conditional.checked ? { condition: test.read(), ...(alternate.checked ? { else_steps: no.read() } : {}) } : {}) } : null;
                        if (a && a.trigger !== "activate" && [...a.steps, ...(a.else_steps ?? [])].some(step => ["navigate", "return", "cue"].includes(step.op)))
                            throw Error("Automatic rules cannot navigate, return or advance cues. Remove those steps or select manual activation.");
                        const b = { ...(bindText.checked ? { text: te.read() } : {}), ...(bindVisible.checked ? { visible: ve.read() } : {}) };
                        return commit(v, [{ op: "set_object_action", element_id: item.id, action: a }, { op: "set_session_binding", element_id: item.id, binding: Object.keys(b).length ? b : null }]);
                    } }] });
    }
    async function graph() {
        await editor.edit();
        const v = version(), result = await editor.api.get("/interaction/graph", v), nodes = slides(), names = new Map(nodes), search = h("input", { type: "search", placeholder: "Search slides, links or automatic rules" }), list = h("div", { class: "interaction-list" });
        if (!current(v))
            throw Error("The presentation changed.");
        const chosen = editor.chosen(), source = chosen.length === 1 && !chosen[0].locked && chosen[0].kind !== "group" && !chosen[0].placeholder ? chosen[0] : undefined;
        const outgoing = new Map(), ruleMap = new Map();
        const variableNames = new Map(records().map(v => [v.id, v.name]));
        for (const edge of result.edges) {
            const rows = outgoing.get(edge.from) ?? [];
            rows.push(edge);
            outgoing.set(edge.from, rows);
        }
        for (const rule of result.automatic_rules ?? []) {
            const rows = ruleMap.get(rule.slide) ?? [];
            rows.push(rule);
            ruleMap.set(rule.slide, rows);
        }
        const ruleLabel = (rule) => "Automatic · " + rule.trigger.replaceAll("_", " ") + (rule.watch ? " · " + (variableNames.get(rule.watch) ?? rule.watch) : "");
        const pageSize = 16, graphWidth = 640, nodeWidth = 290, nodeHeight = 76, rowHeight = 96, left = 12, top = 12;
        let page = 0, graphHeight = 1;
        const zoom = h("input", { type: "range", min: 60, max: 150, step: 10, value: "100" });
        const diagram = s("svg", { attrs: { role: "group", "aria-label": "Visual navigation graph", viewBox: "0 0 640 1" } });
        const diagramStatus = h("p", { class: "muted", attrs: { role: "status" } });
        const prev = button("Previous graph page", () => { if (page > 0) {
            page--;
            renderDiagram(matches());
        } });
        const next = button("Next graph page", () => { page++; renderDiagram(matches()); });
        const visual = h("details", { open: true }, h("summary", { text: "Visual navigation overview" }), note("Solid thin: linear · solid thick: link · dashed: true · dotted: false · dash-dot: ordered. History returns and off-page edges are counted on each node. Exact connections remain in the list."), h("div", { class: "row" }, prev, next, labelled("Graph zoom (%)", zoom)), diagramStatus, h("div", { css: { overflow: "auto", "max-height": "58vh" } }, diagram));
        const dialog = openDialog({ title: "Navigation graph", size: "wide", body: [
                note("Select a slide to open it. Connect from the selected object with a button or drag. The visual overview and connection list use the same native graph."),
                source ? h("div", { class: "interaction-node", attrs: { draggable: true }, text: "Drag link from " + source.name, on: { dragstart: e => e.dataTransfer?.setData("application/x-spt-interaction-source", source.id) } }) : null,
                labelled("Filter", search), button("Review navigation and accessibility", () => {
                    if (!current(v)) {
                        editor.message("The presentation changed. Reopen the graph.", true);
                        return;
                    }
                    dialog.close(null);
                    reviewDeck();
                }), visual, h("h3", { text: "Exact connections" }), list
            ], noCancel: true, actions: [{ label: "Close", run: () => null }] });
        function openSlide(id) {
            if (!current(v)) {
                editor.message("The presentation changed. Reopen the graph.", true);
                return;
            }
            dialog.close(null);
            void editor.switchTo(id);
        }
        let connecting = false;
        async function connect(target) {
            if (!source || connecting)
                return;
            connecting = true;
            try {
                if (source.action && !await confirmDialog({ title: "Replace action?", message: "Replace the selected object's activation with a fixed slide link?" }))
                    return;
                await commit(v, [{ op: "set_slide_link", element_id: source.id, target_slide_id: target }]);
                dialog.close(null);
            }
            finally {
                connecting = false;
            }
        }
        const linkTo = (id) => void connect(id).catch(error => editor.message(String(error), true));
        const dropProps = (id) => ({
            dragover: (e) => { if (source && e.dataTransfer?.types.includes("application/x-spt-interaction-source"))
                e.preventDefault(); },
            drop: (e) => { if (source && e.dataTransfer?.getData("application/x-spt-interaction-source") === source.id) {
                e.preventDefault();
                linkTo(id);
            } }
        });
        function matches() {
            const q = search.value.trim().toLowerCase();
            return nodes.filter(([id, name]) => name.toLowerCase().includes(q) ||
                (outgoing.get(id) ?? []).some(e => (e.kind + " " + (names.get(e.to ?? "") ?? "")).toLowerCase().includes(q)) ||
                (ruleMap.get(id) ?? []).some(rule => ruleLabel(rule).toLowerCase().includes(q)));
        }
        function scale() {
            const factor = Number(zoom.value) / 100;
            diagram.setAttribute("width", String(graphWidth * factor));
            diagram.setAttribute("height", String(graphHeight * factor));
        }
        function renderDiagram(visible) {
            if (!visual.open || !current(v))
                return;
            page = Math.max(0, Math.min(page, Math.ceil(visible.length / pageSize) - 1));
            const shown = visible.slice(page * pageSize, (page + 1) * pageSize);
            const positions = new Map(shown.map(([id], i) => [id, top + i * rowHeight]));
            const visibleEdges = shown.flatMap(([id]) => (outgoing.get(id) ?? []).filter(e => e.to !== null && positions.has(e.to)));
            const marker = "arrow-" + crypto.randomUUID();
            const defs = s("defs", {}, s("marker", { attrs: { id: marker, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 6, markerHeight: 6, orient: "auto" } }, s("path", { attrs: { d: "M0 0L10 5L0 10Z", fill: "currentColor" } })));
            const edges = s("g", { attrs: { "aria-hidden": "true" } });
            const right = left + nodeWidth;
            visibleEdges.slice(0, 160).forEach((edge, i) => {
                const from = positions.get(edge.from) + nodeHeight / 2, to = positions.get(edge.to) + nodeHeight / 2;
                const lane = right + 30 + (i % 13) * 20;
                const dash = edge.kind === "true" ? "8 4" : edge.kind === "false" ? "2 5" : edge.kind === "ordered" ? "8 3 2 3" : undefined;
                const d = from === to ? `M${right} ${from - 12} C${lane} ${from - 36} ${lane} ${to + 36} ${right} ${to + 12}` :
                    `M${right} ${from} C${lane} ${from} ${lane} ${to} ${right} ${to}`;
                edges.append(s("path", { attrs: { d, fill: "none", stroke: "currentColor", "stroke-width": edge.kind === "linear" ? 1 : 2, "stroke-dasharray": dash, opacity: edge.kind === "linear" ? 0.55 : 0.9, "marker-end": "url(#" + marker + ")" } }, s("title", { text: edge.kind + " · " + names.get(edge.from) + " → " + names.get(edge.to ?? "") })));
            });
            const thumbnails = [];
            const groups = shown.map(([id, name]) => {
                const y = positions.get(id);
                const thumb = s("svg", { attrs: { x: left + 8, y: y + 8, width: 100, height: 56, "aria-hidden": "true", "pointer-events": "none" } });
                thumbnails.push({ id, node: thumb });
                const destinations = outgoing.get(id) ?? [];
                const off = destinations.filter(e => e.to !== null && !positions.has(e.to)).length, returns = destinations.filter(e => e.to === null).length;
                const detail = [id === result.start ? "Show start" : "", off ? off + " off-page" : "", returns ? returns + " return" : "", (ruleMap.get(id)?.length ?? 0) ? (ruleMap.get(id)?.length ?? 0) + " auto" : ""].filter(Boolean).join(" · ");
                return s("g", { attrs: { role: "button", tabindex: 0, "aria-label": "Open " + name, "data-graph-slide": id }, css: { cursor: "pointer" }, on: {
                        click: () => openSlide(id), keydown: e => { if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            e.stopPropagation();
                            if (!e.repeat)
                                openSlide(id);
                        } }, ...dropProps(id)
                    } }, s("rect", { attrs: { x: left, y, width: nodeWidth, height: nodeHeight, rx: 5, fill: "currentColor", "fill-opacity": 0.06, stroke: "currentColor", "stroke-width": id === result.start ? 2 : 1 } }), s("rect", { attrs: { x: left + 8, y: y + 8, width: 100, height: 56, fill: "none", stroke: "currentColor", opacity: 0.3 } }), thumb, s("text", { attrs: { x: left + 118, y: y + 25, fill: "currentColor", "font-size": 13 }, text: name.length > 26 ? name.slice(0, 25) + "…" : name }), s("text", { attrs: { x: left + 118, y: y + 46, fill: "currentColor", "font-size": 11 }, text: detail.length > 28 ? detail.slice(0, 27) + "…" : detail }), s("title", { text: name + (detail ? " · " + detail : "") }));
            });
            graphHeight = Math.max(92, top * 2 + shown.length * rowHeight);
            diagram.setAttribute("viewBox", "0 0 " + graphWidth + " " + graphHeight);
            diagram.replaceChildren(defs, edges, ...groups);
            scale();
            for (const { id, node } of thumbnails)
                previewSlide(node, id);
            prev.disabled = page === 0;
            next.disabled = (page + 1) * pageSize >= visible.length;
            diagramStatus.textContent = visible.length ?
                "Slides " + (page * pageSize + 1) + "–" + (page * pageSize + shown.length) + " of " + visible.length + " matching · " + Math.min(visibleEdges.length, 160) + " drawn edges" + (visibleEdges.length > 160 ? " (first 160; see exact connections)" : "") :
                "No matching slides.";
        }
        function render() {
            const visible = matches();
            renderDiagram(visible);
            list.replaceChildren(...visible.slice(0, 200).map(([id, name]) => h("div", { class: "interaction-node", on: dropProps(id) }, h("div", { class: "row" }, button(name, () => openSlide(id)), source ? button("Connect", () => linkTo(id)) : null), ...(outgoing.get(id) ?? []).slice(0, 200).map(e => h("div", { class: "interaction-edge" }, h("span", { class: "muted", text: e.kind + " → " }), e.to ? button(names.get(e.to) ?? e.to, () => openSlide(e.to)) : h("span", { text: "Previous visit" }))), (outgoing.get(id)?.length ?? 0) > 200 ? note("First 200 outgoing connections shown.") : null, ...(ruleMap.get(id) ?? []).map(rule => h("div", { class: "interaction-edge", text: ruleLabel(rule) })))), ...(visible.length > 200 ? [note("First 200 matching slides in this list. Filter or use the graph pages to inspect the rest.")] : []));
        }
        zoom.oninput = scale;
        visual.ontoggle = () => { if (!visual.open)
            diagram.replaceChildren();
        else if (!diagram.childElementCount)
            renderDiagram(matches()); };
        search.oninput = () => { page = 0; render(); };
        render();
    }
    async function rehearse() {
        await editor.edit();
        const v = version(), origin = editor.model.slide.id, events = [], screen = s("svg", { attrs: { role: "group", "aria-label": "Rehearsal slide", tabindex: "0", width: "100%" } }), status = h("p", { attrs: { role: "status" } }), trace = h("pre", { class: "interaction-trace" }), values = h("pre", { class: "interaction-trace" });
        let busy = false;
        const dialog = openDialog({ title: "Isolated interaction rehearsal", size: "wide", body: [note("Reduced-motion deterministic replay. No live-show or document changes."), screen,
                h("div", { class: "row" }, button("Back", () => void run({ action: "back" })), button("Next", () => void run({ action: "next" })), button("Wait 1s", () => void run({ action: "wait", seconds: 1 })), button("Reset", () => { if (!busy) {
                    events.length = 0;
                    void run();
                } })), status, h("h3", { text: "Session values" }), values, h("h3", { text: "Event trace" }), trace], noCancel: true, actions: [{ label: "Close", run: () => null }] });
        const names = new Map(slides());
        async function run(event) {
            if (busy || !dialog.el.isConnected)
                return;
            busy = true;
            try {
                if (!current(v))
                    throw Error("The presentation changed. Reopen rehearsal.");
                const proposed = event ? [...events, event] : events;
                const frame = await editor.api.post("/interaction/simulate", { ...v, slide: origin, events: proposed });
                if (!dialog.el.isConnected)
                    return;
                if (event)
                    events.push(event);
                if (frame.scene) {
                    screen.setAttribute("viewBox", "0 0 " + frame.scene.canvas.width + " " + frame.scene.canvas.height);
                    replaceShowFrame(screen, draw(frame.scene, { activate: id => void run({ action: "activate", target: id }) }));
                }
                else
                    replaceShowFrame(screen);
                status.textContent = (frame.ended ? "End" : names.get(frame.slide_id) ?? frame.slide_id) + " · Cue " + frame.cue + "/" + frame.cue_count + (frame.feedback ? " · " + frame.feedback : "") + (frame.interaction_error ? " · Automatic interaction: " + frame.interaction_error : "");
                values.textContent = Object.entries(frame.session_values ?? {}).map(([key, value]) => (frame.session_names?.[key] ?? key) + ": " + String(value)).join("\n");
                trace.textContent = [...frame.trace.map(t => t.sequence + " " + t.event + " → " + (names.get(t.slide) ?? t.slide)), ...(frame.automatic_trace ?? []).map(t => "Auto " + t.number + " · " + t.event + " · " + t.status + " → " + (names.get(t.slide) ?? t.slide))].join("\n");
            }
            catch (e) {
                status.textContent = e instanceof Error ? e.message : String(e);
            }
            finally {
                busy = false;
            }
        }
        void run();
    }
    return { variables, action, graph, rehearse };
}
