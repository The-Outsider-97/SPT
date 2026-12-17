/** Smart authoring: the deterministic tools, document-to-slides, and shared datasets.
 *  Every suggestion is shown first, previewed on a copy of the deck, and applied only as previewed, as one Undo step. */
import { h, labelled, openDialog, confirmDialog, queryString, replace, s } from "./kit.js";
import { action, note, reasonOf } from "./review.js";
import { display } from "./scene.js";
const SEVERITY = { violation: "Problem", warning: "Check", suggestion: "Suggestion", review: "Needs a look", info: "Note" };
const FINAL = new Set(["completed", "partial", "cancelled", "expired", "failed"]);
export function smart(editor, scopeSelect) {
    const wait = (ms) => new Promise(done => setTimeout(done, ms));
    function scope(wholeDeck = false) {
        const kind = wholeDeck ? "deck" : scopeSelect().value;
        if (kind === "slide")
            return { kind, slide_ids: [editor.model.slide.id] };
        if (kind === "selection") {
            if (!editor.selection.size)
                throw Error("Select the objects first, or change the scope.");
            return { kind, slide_ids: [editor.model.slide.id], element_ids: [...editor.selection] };
        }
        return { kind: "deck" };
    }
    /** Follow a task to its end. Closing the dialog asks the server to cancel it. */
    async function follow(title, start) {
        const origin = editor.model.generation, api = editor.api;
        const status = h("p", { text: "Starting…", attrs: { role: "status" } });
        const dialog = openDialog({ title, size: "narrow", body: [status] });
        let dismissed = false, finished = false;
        void dialog.result.then(() => { dismissed = !finished; });
        let task;
        try {
            await editor.edit();
            task = await start();
            while (!FINAL.has(task.state)) {
                if (dismissed) {
                    await api.post("/smart/cancel", { task_id: task.id });
                    editor.message("Cancelled");
                    return;
                }
                status.textContent = (task.progress?.step || task.step || "Working") + "…";
                await wait(250);
                task = await api.post("/smart/task", { task_id: task.id });
            }
        }
        catch (e) {
            finished = true;
            replace(status, reasonOf(e));
            status.className = "assist-error";
            return;
        }
        finished = true;
        dialog.close();
        if (dismissed || editor.model.generation !== origin)
            return;
        if ((task.state === "completed" || task.state === "partial") && task.result)
            return review(title, task.result, task.state === "partial");
        if (task.state === "cancelled")
            return void editor.message("Cancelled");
        editor.message(task.state === "expired" ? "That took too long and was stopped. Try a smaller scope."
            : (task.error?.message || "The task did not finish") + (task.error?.reason ? " (" + task.error.reason + ")" : ""), true);
    }
    function review(title, proposal, partial) {
        const origin = editor.model.generation;
        const boxes = new Map();
        const pictures = h("div", { class: "smart-pictures", attrs: { "aria-live": "polite" } });
        let approved = null;
        const picked = () => proposal.changes.filter(c => boxes.get(c.id).checked).map(c => c.id);
        const stale = () => { approved = null; replace(pictures); };
        const rows = proposal.changes.map(change => {
            const box = h("input", { type: "checkbox", id: "smart-" + change.id });
            box.onchange = () => {
                if (box.checked && change.group) // alternatives: ticking one unticks the others
                    for (const other of proposal.changes)
                        if (other.group === change.group && other.id !== change.id)
                            boxes.get(other.id).checked = false;
                stale();
            };
            boxes.set(change.id, box);
            return h("div", { class: "assist-planned" }, box, h("span", {}, h("label", { htmlFor: box.id }, h("strong", { text: change.title })), change.detail ? h("span", { class: "muted", text: change.detail }) : null));
        });
        async function preview() {
            const changes = picked();
            if (!changes.length)
                return void replace(pictures, note("Tick at least one change.", true));
            replace(pictures, note("Preparing the preview…"));
            try {
                const out = await editor.api.post("/smart/preview", { ...editor.version(), proposal_id: proposal.id, changes });
                approved = { key: changes.join(), approval: out.approval };
                const picture = (scene, caption) => {
                    if (!scene)
                        return h("figure", {}, h("div", { class: "smart-new muted", text: "New slide" }), h("figcaption", { text: caption }));
                    const svg = s("svg", { class: "smart-slide", attrs: { role: "img", "aria-label": caption } });
                    display(svg, scene);
                    return h("figure", {}, svg, h("figcaption", { text: caption }));
                };
                replace(pictures, ...out.scenes.map(row => h("div", { class: "smart-pair" }, picture(row.before, "Now"), picture(row.after, "After"))), out.scenes_omitted ? note(`${out.scenes_omitted} more slides change and are not pictured.`) : null, out.scenes.length ? null : note("These changes do not alter how a slide looks."));
            }
            catch (e) {
                approved = null;
                replace(pictures, note(reasonOf(e), true));
            }
        }
        const findings = proposal.findings.map(f => h("li", {}, h("strong", { text: SEVERITY[f.severity] || f.severity }), h("span", { text: f.message }), f.basis === "heuristic" ? h("span", { class: "muted", text: "Rule of thumb" }) : null));
        openDialog({
            title, size: "wide",
            body: [
                partial ? note("Some checks could not run. They are listed below; the rest of the result is complete.", true) : null,
                proposal.changes.length ? h("p", { text: "Tick the changes you want, preview them, then apply. One Undo reverses them together." }) : note("No changes to suggest."),
                proposal.changes.length > 3 ? h("div", { class: "row" }, action("Select all", () => { const seen = new Set(); for (const c of proposal.changes) {
                    const box = boxes.get(c.id);
                    box.checked = !c.group || !seen.has(c.group);
                    if (c.group)
                        seen.add(c.group);
                } stale(); }), action("Clear", () => { boxes.forEach(box => { box.checked = false; }); stale(); })) : null,
                rows.length ? h("div", { class: "assist-outline smart-changes" }, ...rows) : null,
                rows.length ? h("div", { class: "row" }, action("Preview", preview)) : null,
                pictures,
                findings.length ? h("details", { attrs: proposal.changes.length ? {} : { open: "" } }, h("summary", { text: `${findings.length} finding${findings.length === 1 ? "" : "s"}` }), h("ul", { class: "assist-list" }, ...findings)) : null,
                proposal.assumptions.length || proposal.limitations.length ? h("details", {}, h("summary", { text: "How this was worked out" }), ...[...proposal.assumptions, ...proposal.limitations].map(t => note(t))) : null,
            ],
            cancelLabel: proposal.changes.length ? "Cancel" : "Close",
            actions: proposal.changes.length ? [{ label: "Apply", kind: "primary", run: async () => {
                        const changes = picked();
                        if (!changes.length)
                            throw Error("Tick at least one change.");
                        if (!approved || approved.key !== changes.join()) {
                            await preview();
                            throw Error("Check the preview, then press Apply.");
                        }
                        const approval = approved.approval;
                        if (editor.model.generation !== origin)
                            throw Error("Return to the original presentation.");
                        let done = false;
                        await editor.enqueue(async () => {
                            const next = await editor.api.post("/smart/apply", { ...editor.version(), slide: editor.model.slide.id, proposal_id: proposal.id, changes, approval });
                            if (editor.model.generation !== origin)
                                return;
                            editor.select([]);
                            editor.render(next);
                            const warning = next.audit && !next.audit.recorded ? " · " + (next.audit.reason || "Provenance record unavailable.") : "";
                            editor.message(`Applied ${changes.length} change${changes.length === 1 ? "" : "s"}` + warning, !!warning);
                            done = true;
                        });
                        if (!done)
                            throw Error("The changes were not applied. The reason is shown in the status bar.");
                        return true;
                    } }] : [],
        });
    }
    function run(capability, title, wholeDeck = false, params = {}) {
        let chosen;
        try {
            chosen = scope(wholeDeck);
        }
        catch (e) {
            return void editor.message(reasonOf(e), true);
        }
        void follow(title, () => editor.api.post("/smart/run", { ...editor.version(), capability, scope: chosen, params }));
    }
    function fromBrief() {
        const file = h("input", { type: "file", id: "briefFile", accept: ".docx,.pdf,.md,.txt,.html" });
        const audience = h("input", { type: "text", id: "briefAudience", maxLength: 300 });
        const minutes = h("input", { type: "number", id: "briefMinutes", min: "1", max: "600" });
        const language = h("select", { id: "briefLanguage" }, h("option", { value: "en", text: "English" }), h("option", { value: "nl", text: "Nederlands" }));
        const dialog = openDialog({
            title: "Plan slides from a document", size: "narrow",
            body: [labelled("Document", file, { hint: "Word, PDF, Markdown, text or HTML. It is read on this computer." }),
                labelled("Audience (optional)", audience), labelled("Minutes to present (optional)", minutes), labelled("Language of the document", language),
                note("SLAI's Reader Agent reads the file. The Privacy and Language agents check the result if they are available. You choose which slides to add.")],
            actions: [{ label: "Plan slides", kind: "primary", run: () => {
                        const picked = file.files?.[0];
                        if (!picked)
                            throw Error("Choose a document first.");
                        return picked;
                    } }],
        });
        void dialog.result.then(picked => {
            if (!picked)
                return;
            const brief = JSON.stringify({ audience: audience.value, language: language.value, duration_minutes: Number(minutes.value) || null });
            void follow("Plan slides from " + picked.name, () => editor.api.upload("/smart/document" + queryString({ name: picked.name, brief, ...editor.version() }), picked));
        });
    }
    function brand() {
        const colors = h("input", { type: "text", id: "brandColors", placeholder: "#112233, #ffffff" });
        const fonts = h("input", { type: "text", id: "brandFonts", placeholder: "Inter, Georgia" });
        const list = (value) => value.split(",").map(v => v.trim()).filter(Boolean);
        const dialog = openDialog({
            title: "Brand rules", size: "narrow",
            body: [labelled("Approved colours", colors, { hint: "Six-digit hex values, separated by commas." }), labelled("Approved fonts", fonts),
                note("Stored with this presentation. The design check uses them. Leave both empty to remove the rules.")],
            actions: [{ label: "Continue", kind: "primary", run: () => ({ colors: list(colors.value), fonts: list(fonts.value) }) }],
        });
        void dialog.result.then(value => { if (value)
            run("design.brand", "Brand rules", true, value); });
    }
    return {
        layout: () => run("layout.arrange", "Layout"),
        titles: () => run("layout.titles", "Line up titles", true),
        design: () => run("design.review", "Colours, fonts and contrast"),
        palette: () => run("design.variants", "Try another palette", true),
        story: () => run("narrative.review", "Story"),
        animation: () => run("animation.review", "Animation"),
        data: () => run("data.review", "Charts and data"),
        fromBrief, brand,
        datasets: () => void datasets(editor),
    };
}
/** RFC 4180 fields, with tabs accepted so a range pasted from a spreadsheet works. */
export function parseTable(text) {
    const first = text.split(/\r?\n/, 1)[0] || "", separator = first.includes("\t") ? "\t" : ",";
    const rows = [];
    let row = [], field = "", quoted = false;
    for (let i = 0; i < text.length; i++) {
        const c = text[i];
        if (quoted) {
            if (c === '"' && text[i + 1] === '"') {
                field += '"';
                i++;
            }
            else if (c === '"')
                quoted = false;
            else
                field += c;
        }
        else if (c === '"' && !field)
            quoted = true;
        else if (c === separator) {
            row.push(field);
            field = "";
        }
        else if (c === "\n" || c === "\r") {
            if (c === "\r" && text[i + 1] === "\n")
                i++;
            row.push(field);
            field = "";
            if (row.some(v => v.trim()))
                rows.push(row);
            row = [];
        }
        else
            field += c;
    }
    if (quoted)
        throw Error("A quoted value is not closed.");
    row.push(field);
    if (row.some(v => v.trim()))
        rows.push(row);
    return rows;
}
const NUMERIC = /^-?(?:0|[1-9]\d*)(?:\.\d+)?$/;
function csvField(value) {
    const text = value === null ? "" : String(value);
    return /[",\r\n\t]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
}
async function datasets(editor) {
    const origin = editor.model.generation;
    const body = h("div", { class: "smart-datasets" });
    openDialog({ title: "Shared data", size: "wide", body: [body], cancelLabel: "Close" });
    async function commit(operations, done) {
        if (editor.model.generation !== origin) {
            editor.message("Return to the original presentation.", true);
            return false;
        }
        await editor.edit();
        let ok = false;
        await editor.enqueue(async () => {
            const next = await editor.api.post("/edit", { ...editor.version(), slide: editor.model.slide.id, action: "apply", operations });
            if (editor.model.generation !== origin)
                return;
            editor.render(next);
            editor.message(done);
            ok = true;
        });
        return ok;
    }
    async function list() {
        replace(body, note("Loading…"));
        try {
            const { datasets: rows } = await editor.api.get("/smart/datasets");
            replace(body, note("A shared dataset can feed several charts, tables and figures. Change it once and every linked object updates, in one Undo step."), rows.length ? h("ul", { class: "assist-list" }, ...rows.map(row => h("li", {}, h("strong", { text: row.name }), note(`${row.rows} rows · ${row.columns.map(c => c.name).join(", ")}`), note(row.users.length ? "Shown by: " + row.users.map(u => `${u.name} (slide ${u.slide_number}${u.current ? "" : ", out of date"})`).join("; ") : "Not shown anywhere yet."), h("div", { class: "row" }, action("Edit data", () => open(row.id)), action("Link selected object", () => link(row)), action("Delete", () => remove(row)))))) : note("This presentation has no shared data yet."), h("div", { class: "row" }, action("New dataset", () => form(null), "primary")));
        }
        catch (e) {
            replace(body, note(reasonOf(e), true));
        }
    }
    async function open(id) {
        try {
            const { dataset } = await editor.api.post("/smart/dataset", { ...editor.version(), dataset_id: id });
            form(dataset);
        }
        catch (e) {
            replace(body, note(reasonOf(e), true));
        }
    }
    function form(existing) {
        const name = h("input", { type: "text", id: "datasetName", maxLength: 200, value: existing?.name || "" });
        const text = h("textarea", { id: "datasetRows", rows: 12, class: "smart-csv", spellcheck: false,
            value: existing ? [existing.columns.map(c => csvField(c.name)).join(","), ...existing.rows.map(r => r.map(csvField).join(","))].join("\n") : "" });
        const error = h("p", { class: "assist-error", attrs: { role: "alert" } });
        async function save() {
            error.textContent = "";
            try {
                const table = parseTable(text.value);
                if (!table.length)
                    throw Error("Enter a heading row, then one line per row.");
                const [head, ...lines] = table;
                lines.forEach((line, i) => { if (line.length !== head.length)
                    throw Error(`Row ${i + 1} has ${line.length} values; the heading has ${head.length}.`); });
                const columns = head.map((title, i) => {
                    const before = existing?.columns.find(c => c.name === title);
                    if (before)
                        return before;
                    const cells = lines.map(line => line[i]).filter(v => v !== "");
                    let key = "c" + (i + 1), n = i + 1;
                    while (existing?.columns.some(c => c.key === key))
                        key = "c" + ++n;
                    return { key, name: title, type: cells.length && cells.every(v => NUMERIC.test(v)) ? "number" : "text" };
                });
                const rows = lines.map((line, r) => line.map((value, i) => {
                    const column = columns[i];
                    if (column.type === "text" || column.type === "date")
                        return value === "" && column.type === "date" ? null : value;
                    if (value === "")
                        return null;
                    if (column.type === "boolean") {
                        if (value !== "true" && value !== "false")
                            throw Error(`Row ${r + 1}, “${column.name}”: enter true or false.`);
                        return value === "true";
                    }
                    if (!NUMERIC.test(value))
                        throw Error(`Row ${r + 1}, “${column.name}”: “${value}” is not a number. Use a point for decimals.`);
                    return Number(value);
                }));
                const dataset = { ...(existing ? { id: existing.id, ...(existing.calculated ? { calculated: existing.calculated } : {}), ...(existing.source ? { source: existing.source } : {}) } : {}), name: name.value.trim(), columns, rows };
                if (await commit([{ op: "put_dataset", dataset, ...(existing ? { expected_version: existing.version } : {}) }], existing ? "Data updated" : "Dataset added"))
                    await list();
                else
                    error.textContent = "The data was not saved. The reason is shown in the status bar.";
            }
            catch (e) {
                error.textContent = reasonOf(e);
            }
        }
        replace(body, labelled("Name", name), labelled("Data", text, { hint: "First line is the column headings. Separate values with commas, or paste cells from a spreadsheet." }), error, h("div", { class: "row" }, action(existing ? "Save and update linked objects" : "Add dataset", save, "primary"), action("Back", list)));
        name.focus();
    }
    function link(row) {
        const items = editor.chosen(), item = items.length === 1 ? items[0] : null;
        const kind = item?.kind;
        if (!item || (kind !== "chart" && kind !== "table" && kind !== "text"))
            return void editor.message("Select one chart, table or text box on the slide first.", true);
        const numeric = row.columns.filter(c => c.type === "number" || c.type === "integer");
        const option = (c) => h("option", { value: c.key, text: c.name });
        const category = h("select", { id: "linkCategory" }, ...row.columns.map(option));
        const value = h("select", { id: "linkValue" }, ...numeric.map(option));
        const aggregate = h("select", { id: "linkAggregate" }, ...(kind === "text" ? [] : [h("option", { value: "none", text: "Each row" })]), ...[["sum", "Sum"], ["mean", "Average"], ["count", "Count"], ["min", "Smallest"], ["max", "Largest"]].map(([v, t]) => h("option", { value: v, text: t })));
        const missing = h("select", { id: "linkMissing" }, h("option", { value: "error", text: "Stop and tell me" }), h("option", { value: "skip", text: "Leave the row out" }), h("option", { value: "zero", text: "Show as zero" }));
        const fields = kind === "chart" ? [labelled("Labels", category), labelled("Values", value), labelled("Combine rows with the same label", aggregate), labelled("If a value is missing", missing)]
            : kind === "text" ? [labelled("Column", value), labelled("Show", aggregate)] : [note("The table will show every column of this dataset.")];
        const binding = () => kind === "chart" ? { dataset: row.id, category: category.value, series: [value.value], aggregate: aggregate.value, missing: missing.value }
            : kind === "text" ? { dataset: row.id, column: value.value, aggregate: aggregate.value } : { dataset: row.id, columns: row.columns.map(c => c.key) };
        replace(body, h("p", { text: `Show “${row.name}” in the selected ${kind === "text" ? "text box" : kind}. Its current content is replaced; Undo brings it back.` }), ...fields, h("div", { class: "row" }, action("Link", async () => { if (await commit([{ op: "bind_dataset", element_id: item.id, binding: binding() }], "Linked"))
            await list(); }, "primary"), action("Back", list)));
    }
    async function remove(row) {
        const used = row.users.length;
        if (!await confirmDialog({ title: "Delete “" + row.name + "”?", danger: true, confirmLabel: "Delete dataset",
            message: used ? `${used} object${used === 1 ? "" : "s"} will keep what they show now and will no longer update.` : "Nothing on the slides uses it." }))
            return;
        if (await commit([{ op: "remove_dataset", dataset_id: row.id, detach: used > 0 }], "Dataset deleted"))
            await list();
    }
    await list();
}
