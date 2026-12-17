/** Section editing is a view of native records. All changes go through the editor transaction queue. */
import { confirmDialog, h, openDialog, promptDialog } from "./kit.js";
import { assignSections, moveSection, orderedSections, sectionNeighbor } from "./section-plan.js";
export function sectionTools(editor, blocked) {
    function available() {
        return !Array.isArray(editor.model.sections) ? "This paired SLAI version does not expose native section editing." :
            editor.model.read_only ? "This presentation is read-only." : blocked();
    }
    function show() {
        const reason = available();
        if (reason) {
            editor.message(reason, true);
            return;
        }
        const generation = editor.model.generation;
        const picked = new Set(editor.slidePicks());
        const expanded = new Set();
        const pageSize = 50;
        let page = 0, busy = false;
        const sections = () => editor.model.sections ?? [];
        const order = () => editor.model.slides.map(s => s.id);
        const search = h("input", { type: "search", placeholder: "Find slides or sections", attrs: { "aria-label": "Find slides or sections" } });
        const destination = h("select", { attrs: { "aria-label": "Destination section" } });
        const count = h("p", { class: "muted", attrs: { role: "status" } });
        const sectionList = h("div", { class: "section-records" });
        const slideList = h("div", { class: "section-members" });
        const previous = h("button", { class: "btn small", type: "button", text: "Previous page" });
        const next = h("button", { class: "btn small", type: "button", text: "Next page" });
        const action = (label, run, disabled = false, aria) => h("button", { class: "btn small", type: "button", text: label, disabled, attrs: { "aria-label": aria }, on: { click: () => { void run(); } } });
        const create = action("New section from selection…", () => nameSection());
        const assign = action("Assign selected slides", () => {
            if (!destination.value)
                return;
            return apply(() => assignSections(order(), sections(), [...picked], destination.value === "@none" ? null : destination.value));
        });
        const selectPage = action("Select page", () => { for (const slide of matching().slice(page * pageSize, (page + 1) * pageSize))
            picked.add(slide.id); paint(); });
        const clear = action("Clear selection", () => { picked.clear(); paint(); });
        const body = h("div", { class: "section-tools" }, h("p", { class: "muted", text: "Sections label native slide membership. Reordering a section moves its member slides as one block; other slides retain their relative order." }), search, count, h("div", { class: "row section-assign" }, destination, assign, create, clear), sectionList, h("div", { class: "row" }, selectPage, previous, next), slideList);
        const dialog = openDialog({ title: "Manage sections", size: "wide", body, focus: () => search, cancelLabel: "Close" });
        const active = () => dialog.el.isConnected && editor.model.generation === generation;
        function matching() {
            const q = search.value.trim().toLowerCase();
            const names = new Map(sections().flatMap(s => s.slide_ids.map(id => [id, s.name])));
            return editor.model.slides.filter(s => !q || (s.title + " " + (names.get(s.id) ?? "")).toLowerCase().includes(q));
        }
        async function apply(plan, expected = editor.model.revision) {
            if (!active() || busy)
                return;
            const denied = available();
            if (denied) {
                editor.message(denied, true);
                return;
            }
            busy = true;
            for (const control of body.querySelectorAll("button,input,select"))
                control.disabled = true;
            try {
                await editor.edit(() => {
                    if (editor.model.generation !== generation || editor.model.revision !== expected)
                        throw Error("The presentation changed. Review the sections and try again.");
                    return plan();
                });
            }
            finally {
                busy = false;
                search.disabled = destination.disabled = false;
                if (active()) {
                    paint();
                    search.focus({ preventScroll: true });
                }
            }
        }
        async function nameSection(section) {
            if (!active() || busy)
                return;
            const expected = editor.model.revision, ids = [...picked];
            const name = await promptDialog({ title: section ? "Rename section" : "Create section", label: "Section name",
                value: section?.name ?? "", maxLength: 250, confirmLabel: section ? "Rename" : "Create" });
            if (!name || !active())
                return;
            if (section)
                return apply(() => [{ op: "update_section", section_id: section.id, updates: { name } }], expected);
            const id = crypto.randomUUID();
            return apply(() => assignSections(order(), sections(), ids, id, { id, name }), expected);
        }
        async function remove(section, withSlides) {
            const expected = editor.model.revision;
            if (!await confirmDialog({ title: withSlides ? "Delete section and slides?" : "Remove section?",
                message: withSlides ? "Delete “" + section.name + "” and its " + section.slide_ids.length + " slides?" : "Remove “" + section.name + "” but keep its slides?",
                detail: withSlides ? "Incoming links may be removed. This is one undoable edit." : "The member slides become unassigned.", confirmLabel: withSlides ? "Delete slides" : "Remove section", danger: true }))
                return;
            return apply(() => [{ op: "remove_section", section_id: section.id },
                ...(withSlides ? section.slide_ids.map(id => ({ op: "remove_slide", slide_id: id, unlink: true })) : [])], expected);
        }
        function move(section, delta) {
            return apply(() => {
                const target = sectionNeighbor(order(), section, delta);
                return target ? [{ op: "reorder_slides", slide_order: moveSection(order(), section, target, delta > 0) }] : [];
            });
        }
        function paint() {
            if (!active())
                return;
            const ids = order(), live = new Set(ids);
            for (const id of picked)
                if (!live.has(id))
                    picked.delete(id);
            const groups = orderedSections(ids, sections()), saved = destination.value;
            destination.replaceChildren(new Option("Choose destination…", ""), new Option("Unassigned", "@none"), ...groups.map(s => new Option(s.name + " (" + s.slide_ids.length + ")", s.id)));
            if ([...destination.options].some(o => o.value === saved))
                destination.value = saved;
            assign.disabled = !picked.size || !destination.value;
            create.disabled = !picked.size;
            clear.disabled = !picked.size;
            const q = search.value.trim().toLowerCase();
            const matches = matching(), matchingIds = new Set(matches.map(s => s.id));
            sectionList.replaceChildren(...groups.filter(s => !q || s.name.toLowerCase().includes(q) || s.slide_ids.some(id => matchingIds.has(id))).map(section => {
                const members = ids.filter(id => section.slide_ids.includes(id));
                const first = sectionNeighbor(ids, section, -1), last = sectionNeighbor(ids, section, 1);
                const summary = h("summary", { text: section.name + " · " + members.length + " slides", draggable: members.length > 0,
                    attrs: { title: "Expand section controls. Drag onto another section to move its slides." } });
                const details = h("details", { open: expanded.has(section.id) }, summary, h("div", { class: "row section-actions" }, action("Select members", () => { members.forEach(id => picked.add(id)); paint(); }, !members.length, "Select members of " + section.name), action("Rename…", () => nameSection(section), false, "Rename " + section.name), action("Duplicate", () => apply(() => [{ op: "duplicate_section", section_id: section.id, new_section_id: crypto.randomUUID() }]), false, "Duplicate " + section.name), action("Move earlier", () => move(section, -1), !first, "Move " + section.name + " earlier"), action("Move later", () => move(section, 1), !last, "Move " + section.name + " later"), action("Remove…", () => remove(section, false), false, "Remove section " + section.name), action("Delete slides…", () => remove(section, true), !members.length || members.length >= ids.length, "Delete slides in " + section.name)));
                details.addEventListener("toggle", () => { if (details.open)
                    expanded.add(section.id);
                else
                    expanded.delete(section.id); });
                summary.addEventListener("dragstart", e => {
                    e.dataTransfer?.setData("application/x-spt-section", section.id);
                    if (e.dataTransfer)
                        e.dataTransfer.effectAllowed = "move";
                });
                summary.addEventListener("dragover", e => { if (e.dataTransfer?.types.includes("application/x-spt-section") && members.length)
                    e.preventDefault(); });
                summary.addEventListener("drop", e => {
                    const id = e.dataTransfer?.getData("application/x-spt-section");
                    const source = sections().find(s => s.id === id);
                    if (!source || id === section.id || !members.length)
                        return;
                    e.preventDefault();
                    const after = e.clientY > summary.getBoundingClientRect().top + summary.getBoundingClientRect().height / 2;
                    void apply(() => [{ op: "reorder_slides", slide_order: moveSection(order(), source, members[after ? members.length - 1 : 0], after) }]);
                });
                return details;
            }));
            const pages = Math.max(1, Math.ceil(matches.length / pageSize));
            page = Math.min(page, pages - 1);
            previous.disabled = page === 0;
            next.disabled = page >= pages - 1;
            selectPage.disabled = !matches.length;
            count.textContent = picked.size + " selected · " + matches.length + " matching slides · Page " + (page + 1) + " of " + pages;
            const names = new Map(groups.flatMap(s => s.slide_ids.map(id => [id, s.name])));
            slideList.replaceChildren(...matches.slice(page * pageSize, (page + 1) * pageSize).map(slide => {
                const text = (ids.indexOf(slide.id) + 1) + " · " + slide.title + (slide.hidden ? " (hidden)" : "") + " — " + (names.get(slide.id) ?? "Unassigned");
                const box = h("input", { type: "checkbox", checked: picked.has(slide.id), on: { change: () => {
                            if (box.checked)
                                picked.add(slide.id);
                            else
                                picked.delete(slide.id);
                            assign.disabled = !picked.size || !destination.value;
                            create.disabled = clear.disabled = !picked.size;
                            count.textContent = picked.size + " selected · " + matches.length + " matching slides · Page " + (page + 1) + " of " + pages;
                        } } });
                return h("label", { class: "section-member" }, box, h("span", { text }));
            }));
        }
        search.oninput = () => { page = 0; paint(); };
        destination.onchange = () => { assign.disabled = !destination.value || !picked.size; };
        previous.onclick = () => { page--; paint(); };
        next.onclick = () => { page++; paint(); };
        paint();
    }
    return { show, available };
}
