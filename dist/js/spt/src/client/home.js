/** Home: a view of the workspace, not a document. It lists what was recovered, the latest and the favourite presentations,
 *  and starts new work. Showing it closes nothing and stops nothing: open presentations, autosave and a running slide show carry
 *  on behind it, and choosing a tab (or opening anything) brings the editor back. */
import { ApiError, confirmDialog, glyph, h, openDialog } from "./kit.js";
const $ = (id) => document.getElementById(id);
const when = (seconds) => (seconds ? new Date(seconds * 1000).toLocaleString() : "");
const matches = (text, query) => !query || text.some((t) => t.toLowerCase().includes(query));
export function home(editor, hooks) {
    const root = $("home"), button = $("homeBtn");
    let data, query = "", sort = "manual", failure = "";
    const visible = () => !root.hidden;
    const behind = () => Array.from(root.parentElement.querySelectorAll(".app-ribbon, .app-body"));
    async function load() {
        try {
            data = await editor.api.get("/home", { sort });
            failure = "";
        }
        catch (e) {
            failure = e instanceof Error ? e.message : String(e);
        }
        paint();
    }
    const tag = (text, title = "") => h("span", { class: "home-tag", text, title });
    const note = (text) => h("p", { class: "muted", text });
    /* ---------------------------------------------------------------- actions */
    async function openEntry(entry) {
        try {
            const result = await editor.api.post("/home/open", { document: entry.document });
            if (result.select)
                await hooks.tabs.select(result.select);
            else if (result.state)
                await hooks.tabs.adopt(result.state, "Opened " + entry.title + " from its recovery copy");
            hide();
        }
        catch (e) {
            editor.message(e instanceof Error ? e.message : String(e), true);
            await load();
        }
    }
    async function pin(entry, on, position) {
        try {
            await editor.api.post("/home/favorite", { document: entry.document, pin: on, ...(position === undefined ? {} : { position }) });
        }
        catch (e) {
            editor.message(String(e), true);
        }
        await load();
    }
    function showPreview(session, title, manual = false) {
        void editor.api.get("/recovery/preview", { session, ...(manual ? { manual: "1" } : {}) }).then((p) => {
            openDialog({ title: "Preview · " + title, noCancel: true, size: "wide",
                body: [h("img", { class: "home-preview", alt: "First slide of the recovery copy", attrs: { src: "data:image/svg+xml;charset=utf-8," + encodeURIComponent(p.svg) } }),
                    h("p", { class: "muted", text: p.slides + " slide" + (p.slides === 1 ? "" : "s") + " · revision " + p.revision })],
                actions: [{ label: "Close", kind: "primary", run: () => true }] });
        }, (e) => editor.message(String(e), true));
    }
    function showCompare(item) {
        void editor.api.get("/recovery/compare", { session: item.session, revision: String(item.revision) }).then((c) => {
            const list = (label, names) => names.length ? [h("h4", { text: label + " (" + names.length + ")" }), h("ul", {}, ...names.slice(0, 40).map((n) => h("li", { text: n })))] : [];
            const body = !c.changes ? [h("p", { text: "There is nothing to compare this copy with: the presentation is not open and no file save was kept." })]
                : [h("p", { text: "This recovery copy has " + c.slides + " slides; " + c.against + " has " + c.other_slides + "." }),
                    ...list("Slides only in the recovery copy", c.changes.added), ...list("Slides only in " + c.against, c.changes.removed), ...list("Slides that differ", c.changes.changed),
                    ...(!c.changes.added.length && !c.changes.removed.length && !c.changes.changed.length ? [h("p", { text: "They are the same." })] : [])];
            openDialog({ title: "Compare · " + c.title, noCancel: true, body, actions: [{ label: "Close", kind: "primary", run: () => true }] });
        }, (e) => editor.message(String(e), true));
    }
    async function recover(item, manual = false) {
        return editor.api.post("/recovery", { ...editor.version(), session: item.session, action: manual ? "manual" : "recover", snapshot: null });
    }
    async function discard(item) {
        const what = item.kind === "snapshot" ? "recovery copies of “" + item.title + "”" : "this unfinished edit";
        if (!await confirmDialog({ title: "Discard?", message: "This permanently removes " + what + " from this computer.", confirmLabel: "Discard", danger: true }))
            return;
        try {
            if (item.kind === "snapshot")
                await editor.api.post("/recovery", { ...editor.version(), session: item.session, action: "discard" });
            else
                await editor.api.post("/drafts/discard", { session: item.session, key: item.key });
        }
        catch (e) {
            editor.message(String(e), true);
        }
        await load();
    }
    /** An unfinished edit: take its presentation to the front (recovering it first if it was closed), then restore the edit there. */
    async function restoreDraft(item) {
        try {
            let session = item.session;
            if (item.open)
                await hooks.tabs.select(session);
            else {
                const sibling = data?.recovered.find((r) => r.kind === "snapshot" && r.session === item.session);
                const state = await recover(sibling ?? { kind: "snapshot", session, title: item.title, saved: item.saved, revision: 0, size: 0, document: null, manual: false }, !sibling).catch(() => recover({ kind: "snapshot", session, title: item.title, saved: 0, revision: 0, size: 0, document: null, manual: true }, true));
                await hooks.tabs.adopt(state, "Recovered " + item.title);
                session = state.generation;
            }
            hide(false); // this draft is being restored now: it must not be offered again
            const row = { ...item, session, kind: item.kind_of };
            const next = await hooks.log.restore(row, session);
            if (next) {
                editor.render(next);
                editor.message("Draft recovered · Undo takes it back");
            }
        }
        catch (e) {
            editor.message(e instanceof ApiError ? e.friendly : e instanceof Error ? e.message : String(e), true);
            await load();
        }
    }
    /* ---------------------------------------------------------------- drawing */
    function recoveredRow(item) {
        const row = h("li", { class: "home-item", attrs: { "data-kind": item.kind } });
        const lead = h("div", { class: "home-lead" }, h("strong", { text: item.title }));
        const actions = h("div", { class: "home-actions" });
        if (item.kind === "snapshot") {
            lead.append(h("small", { text: "Unsaved work · revision " + item.revision + " · " + when(item.saved) }));
            actions.append(h("button", { type: "button", class: "btn small", text: "Preview", on: { click: () => showPreview(item.session, item.title) } }), h("button", { type: "button", class: "btn small", text: "Compare", on: { click: () => showCompare(item) } }), h("button", { type: "button", class: "btn small primary", text: "Recover", on: { click: async () => {
                        try {
                            const state = await recover(item);
                            await hooks.tabs.adopt(state, "Recovered " + item.title + " · save a copy to keep it");
                            hide();
                        }
                        catch (e) {
                            editor.message(String(e), true);
                            await load();
                        }
                    } } }));
        }
        else {
            lead.append(h("small", { text: (item.damaged ? "Unreadable draft" : item.summary || "Unfinished edit") + " · " + when(item.saved) }));
            if (item.preview?.text)
                lead.append(h("blockquote", { class: "draft-preview", text: item.preview.text.slice(0, 200) }));
            if (item.changed)
                lead.append(tag("The presentation changed since", "You will be asked before it is restored."));
            if (!item.damaged)
                actions.append(h("button", { type: "button", class: "btn small primary", text: "Restore edit", on: { click: () => void restoreDraft(item) } }));
        }
        actions.append(h("button", { type: "button", class: "btn small", text: "Discard", on: { click: () => void discard(item) } }));
        row.append(lead, actions);
        return row;
    }
    function entryRow(entry, favourites, index, last) {
        const row = h("li", { class: "home-item" });
        const available = entry.availability !== "missing";
        const status = entry.availability === "open" ? tag("Open in a tab") : entry.availability === "recovery" ? tag("Recovery copy", "Opens the newest copy SPT kept") :
            tag("Not available", "No copy is kept here. Use Open to choose the file again.");
        const open = h("button", { type: "button", class: "btn small" + (available ? " primary" : ""), text: "Open", disabled: !available,
            title: available ? "" : "No copy is kept here. Use Open… to choose the file again.", on: { click: () => void openEntry(entry) } });
        const star = h("button", { type: "button", class: "btn small ghost", title: (favourites || entry.favorite ? "Unpin" : "Pin") + " " + entry.title,
            attrs: { "aria-pressed": String(favourites || Boolean(entry.favorite)), "aria-label": (favourites || entry.favorite ? "Unpin " : "Pin ") + entry.title },
            on: { click: () => void pin(entry, !(favourites || entry.favorite)) } }, glyph("star"));
        star.classList.toggle("on", favourites || Boolean(entry.favorite));
        const actions = h("div", { class: "home-actions" }, open, star);
        if (favourites && sort === "manual" && !query) {
            actions.append(h("button", { type: "button", class: "btn small ghost", text: "↑", title: "Move up", disabled: index === 0, attrs: { "aria-label": "Move " + entry.title + " up" }, on: { click: () => void pin(entry, true, index - 1) } }), h("button", { type: "button", class: "btn small ghost", text: "↓", title: "Move down", disabled: index === last, attrs: { "aria-label": "Move " + entry.title + " down" }, on: { click: () => void pin(entry, true, index + 1) } }));
        }
        row.append(h("div", { class: "home-lead" }, h("strong", { text: entry.title }), h("small", { text: entry.name + (favourites ? "" : " · " + when(entry.saved || entry.opened)) }), status), actions);
        return row;
    }
    function section(id, title, items, empty, extra) {
        return h("section", { class: "home-section", attrs: { "aria-labelledby": id } }, h("div", { class: "home-head" }, h("h2", { id, text: title }), ...(extra ? [extra] : [])), items.length ? h("ul", { class: "home-list" }, ...items) : note(empty));
    }
    function paint() {
        if (!visible())
            return;
        const body = $("homeBody");
        if (!data) {
            body.replaceChildren(note(failure || "Loading…"));
            return;
        }
        const q = query.trim().toLowerCase();
        const recovered = data.recovered.filter((r) => matches([r.title, r.kind === "draft" ? r.summary ?? "" : "", "recovered"], q));
        const latest = data.latest.filter((r) => matches([r.title, r.name], q));
        const favourites = data.favorites.filter((r) => matches([r.title, r.name], q));
        const sorter = h("select", { attrs: { "aria-label": "Sort favourites" } }, new Option("My order", "manual"), new Option("Name", "name"), new Option("Date pinned", "date"));
        sorter.value = sort;
        sorter.onchange = () => { sort = sorter.value; void load(); };
        const clear = h("button", { type: "button", class: "btn small", text: "Clear history", disabled: !data.latest.length, on: { click: async () => {
                    if (!await confirmDialog({ title: "Clear the Latest list?", message: "Your presentations and favourites stay. Only the list of latest presentations is emptied.", confirmLabel: "Clear history", danger: true }))
                        return;
                    await editor.api.post("/home/clear", {});
                    await load();
                } } });
        const off = !data.settings.enabled ? [h("p", { class: "home-warn", role: "status", text: "Autosave is off, so SPT keeps no recovery copies or drafts. Turn it on in Autosave and recovery settings." })] : [];
        body.replaceChildren(...off, ...(data.recovered.length ? [section("homeRecovered", "Recovered", recovered.map(recoveredRow), q ? "Nothing recovered matches." : "")] : []), section("homeFavorites", "Favorites", favourites.map((e, i) => entryRow(e, true, i, favourites.length - 1)), q ? "No favourite matches." : "Pin a presentation with its star to keep it here.", sorter), section("homeLatest", "Latest", latest.map((e, i) => entryRow(e, false, i, latest.length - 1)), q ? "No presentation matches." : "Presentations you open appear here.", clear));
    }
    /* ---------------------------------------------------------------- showing and hiding */
    async function show() {
        await editor.edit(); // finish a half-typed field first; nothing else is touched
        await hooks.log.flush();
        const frame = root.parentElement;
        root.style.top = frame.querySelector("header").getBoundingClientRect().height + "px"; // it covers the ribbon and the work area,
        root.style.bottom = (frame.querySelector("footer")?.getBoundingClientRect().height ?? 0) + "px"; // not the title bar or the status bar
        root.hidden = false;
        $("commandSearch").disabled = true;
        for (const part of behind())
            part.inert = true; // nothing behind Home can be reached by keyboard
        document.body.dataset["view"] = "home";
        button.setAttribute("aria-pressed", "true");
        paint();
        await load();
        $("homeSearch").focus();
    }
    function hide(offer = true) {
        if (root.hidden)
            return;
        root.hidden = true;
        $("commandSearch").disabled = false;
        for (const part of behind())
            part.inert = false;
        delete document.body.dataset["view"];
        button.setAttribute("aria-pressed", "false");
        if (offer)
            void hooks.log.offer();
    }
    button.onclick = () => (visible() ? hide() : void show());
    $("homeSearch").oninput = (e) => { query = e.target.value; paint(); };
    $("homeNew").onclick = () => { hide(); void hooks.tabs.create(); };
    $("homeTemplates").onclick = () => { hide(); hooks.templates(); };
    $("homeOpen").onclick = () => hooks.openFiles();
    const startup = $("homeStartup");
    startup.onchange = async () => {
        try {
            await editor.api.post("/autosave", { home: startup.checked });
        }
        catch (e) {
            editor.message(String(e), true);
            startup.checked = !startup.checked;
        }
    };
    root.addEventListener("keydown", (e) => { if (e.key === "Escape" && !e.target.closest("dialog,.menu")) {
        e.preventDefault();
        hide();
    } });
    return { show, hide, visible, refresh: load, setStartup(on) { startup.checked = on; } };
}
