import { h, openMenu, promptDialog } from "./kit.js";
import { display } from "./scene.js";
import { roleName } from "./templates.js";
const MIME = "application/x-spt-slide";
export function slideList(editor, list, copies) {
    const previews = new Map();
    let previewRevision = "";
    let observer;
    let queue = [];
    let loading = 0;
    const signature = () => editor.model.generation + "/" + editor.model.revision;
    const position = (id) => editor.model.slides.findIndex((s) => s.id === id);
    const slideOf = (id) => editor.model.slides[position(id)];
    /** Slides picked with Ctrl/Cmd or Shift click, for actions on several slides (a layout, a template). */
    const picked = new Set();
    let anchor = "";
    const picks = () => {
        const ids = editor.model.slides.map((s) => s.id).filter((id) => picked.has(id));
        return ids.length > 1 ? ids : [editor.model.slide.id];
    };
    function pick(id, event) {
        if (!(event.ctrlKey || event.metaKey || event.shiftKey)) {
            picked.clear();
            anchor = id;
            return false;
        }
        const order = editor.model.slides.map((s) => s.id);
        if (event.shiftKey) {
            const [a, b] = [order.indexOf(anchor || editor.model.slide.id), order.indexOf(id)].sort((x, y) => x - y);
            picked.clear();
            for (const slide of order.slice(a, b + 1))
                picked.add(slide);
        }
        else {
            if (!picked.size)
                picked.add(editor.model.slide.id);
            if (picked.has(id))
                picked.delete(id);
            else
                picked.add(id);
            anchor = id;
        }
        return true;
    }
    async function load() {
        while (loading < 2 && queue.length) {
            const {node, revision} = queue.shift();
            const id = node.dataset["slide"];
            if (!node.isConnected || revision !== signature())
                continue;
            loading++;
            editor.api.get("/previews/" + id, editor.version())
                .then((scene) => {
                if (revision !== signature() || !node.isConnected)
                    return;
                if (previews.size >= 32)
                    previews.delete(previews.keys().next().value);
                previews.set(id, scene);
                display(node, scene);
            })
                .catch(() => { })
                .finally(() => { loading--; void load(); });
        }
    }
    /** Shared revision-bound thumbnail loader for the slide list and interaction graph. */
    function preview(node, id, lazy = false) {
        node.dataset["slide"] = id;
        if (previewRevision !== signature()) {
            previews.clear();
            previewRevision = signature();
        }
        const cached = previews.get(id);
        if (id === editor.model.slide.id)
            display(node, editor.model.scene);
        else if (cached)
            display(node, cached);
        else if (lazy && observer)
            observer.observe(node);
        else {
            queue.push({node, revision: signature()});
            void load();
        }
    }
    /** Put `id` before or after `target`. Worked out when sent, so it follows moves queued before it. */
    function move(id, target, after) {
        if (id === target)
            return Promise.resolve();
        return editor.edit(() => {
            const order = editor.model.slides.map((s) => s.id).filter((s) => s !== id);
            const at = order.indexOf(target);
            if (at < 0)
                throw Error("That slide no longer exists.");
            order.splice(at + (after ? 1 : 0), 0, id);
            return [{ op: "reorder_slides", slide_order: order }];
        });
    }
    function shift(id, delta) {
        const other = editor.model.slides[position(id) + delta];
        return other ? move(id, other.id, delta > 0) : Promise.resolve();
    }
    const remove = (slide) => editor.edit([{ op: "remove_slide", slide_id: slide.id, unlink: true }]);
    const hide = (slide) => editor.edit([{ op: "update_slide", slide_id: slide.id, updates: { hidden: !slide.hidden } }]);
    const duplicate = (slide) => editor.edit([{ op: "duplicate_slide", slide_id: slide.id, index: position(slide.id) + 1 }], { select_added_slide: true }, []);
    async function rename(slide) {
        const title = await promptDialog({ title: "Rename slide", label: "Slide title", value: slide.title, maxLength: 250, confirmLabel: "Rename" });
        if (title?.trim())
            await editor.edit([{ op: "update_slide", slide_id: slide.id, updates: { title: title.trim() } }]);
    }
    /** A cut or deleted slide can be undone, but ask first when there is only one: a deck always keeps a slide. */
    const onlyOne = () => editor.model.slides.length <= 1;
    function menu(slide, anchor, at) {
        const clip = editor.model.clipboard;
        openMenu(anchor, [
            { label: "Cut", icon: "cut", disabled: onlyOne(), run: () => void copies.copySlide(slide.id, true) },
            { label: "Copy", icon: "copy", run: () => void copies.copySlide(slide.id) },
            { label: "Copy slides together…", icon: "copy", run: () => void copies.copySlides(slide.id) },
            { label: "Copy its contents", icon: "copy", run: () => void copies.copyContents(slide.id) },
            { label: clip?.kind === "elements" ? `Paste ${clip.label} here` : "Paste after", icon: "paste", disabled: !clip, run: () => void copies.paste(slide.id) },
            "separator",
            { label: "Text box", icon: "edit", run: () => void editor.addTextBox(undefined, slide.id) },
            { label: "Duplicate", icon: "duplicate", run: () => void duplicate(slide) },
            { label: "Rename…", icon: "edit", run: () => void rename(slide) },
            { label: slide.hidden ? "Show in slide show" : "Hide", icon: "eye", run: () => void hide(slide) },
            "separator",
            { label: "Delete", icon: "trash", danger: true, disabled: onlyOne(), run: () => void remove(slide) },
        ], { label: "Slide menu", ...(at ? { at } : {}) });
    }
    const marks = () => {
        for (const li of list.querySelectorAll("li"))
            li.classList.remove("drop-before", "drop-after");
    };
    const below = (event, li) => {
        const box = li.getBoundingClientRect();
        return event.clientY > box.top + box.height / 2;
    };
    list.addEventListener("dragstart", (event) => {
        const li = event.target.closest("li[data-slide]");
        if (!li || !event.dataTransfer)
            return;
        event.dataTransfer.setData(MIME, li.dataset["slide"]);
        event.dataTransfer.effectAllowed = "move";
        li.classList.add("dragging");
    });
    list.addEventListener("dragend", () => {
        marks();
        for (const li of list.querySelectorAll(".dragging"))
            li.classList.remove("dragging");
    });
    list.addEventListener("dragover", (event) => {
        if (!event.dataTransfer?.types.includes(MIME))
            return;
        event.preventDefault();
        marks();
        const li = event.target.closest("li") ?? list.lastElementChild;
        li?.classList.add(event.target.closest("li") && !below(event, li) ? "drop-before" : "drop-after");
    });
    list.addEventListener("dragleave", (event) => {
        if (!list.contains(event.relatedTarget))
            marks();
    });
    list.addEventListener("drop", (event) => {
        const id = event.dataTransfer?.getData(MIME);
        if (!id)
            return;
        event.preventDefault();
        marks();
        const over = event.target.closest("li[data-slide]");
        const li = over ?? list.lastElementChild;
        if (li)
            void move(id, li.dataset["slide"], over ? below(event, over) : true);
    });
    list.addEventListener("contextmenu", (event) => {
        const li = event.target.closest("li[data-slide]");
        const slide = li && slideOf(li.dataset["slide"]);
        if (!slide)
            return;
        event.preventDefault();
        const button = li.querySelector("button");
        // The menu key and Shift+F10 give no pointer position: open the menu under the thumbnail.
        menu(slide, button, event.clientX || event.clientY ? { x: event.clientX, y: event.clientY } : undefined);
    });
    list.addEventListener("keydown", (event) => {
        const li = event.target.closest("li[data-slide]");
        const slide = li && slideOf(li.dataset["slide"]);
        if (!slide)
            return;
        const mod = event.ctrlKey || event.metaKey, key = event.key.toLowerCase();
        let run = null;
        if (mod && key === "c")
            run = () => copies.copySlide(slide.id);
        else if (mod && key === "x")
            run = () => (onlyOne() ? undefined : copies.copySlide(slide.id, true));
        else if (mod && key === "v")
            run = () => copies.paste(slide.id);
        else if (mod && key === "d")
            run = () => duplicate(slide);
        else if (key === "delete" || key === "backspace")
            run = () => (onlyOne() ? undefined : remove(slide));
        else if (key === "f2")
            run = () => rename(slide);
        else if (event.altKey && key === "arrowup")
            run = () => shift(slide.id, -1);
        else if (event.altKey && key === "arrowdown")
            run = () => shift(slide.id, 1);
        else if (key === "arrowup" || key === "arrowdown") {
            run = () => {
                const next = editor.model.slides[position(slide.id) + (key === "arrowup" ? -1 : 1)];
                return next && editor.switchTo(next.id);
            };
        }
        if (!run)
            return;
        event.preventDefault();
        event.stopPropagation();
        void run();
    });
    const tag = (slide) => {
        const name = slide.role && !["content", "blank"].includes(slide.role) ? roleName(slide.role) : "";
        return name ? h("span", { class: "role-tag", text: name, attrs: { title: "This slide's layout role" } }) : null;
    };
    function paintPicks() {
        for (const li of list.querySelectorAll("li[data-slide]"))
            li.classList.toggle("picked", picked.has(li.dataset["slide"]));
    }
    function render(label) {
        observer?.disconnect();
        queue = [];
        for (const id of [...picked])
            if (position(id) < 0)
                picked.delete(id);
        if (previewRevision !== signature()) {
            previews.clear();
            previewRevision = signature();
        }
        const observedRevision = signature();
        const observed = new IntersectionObserver((entries) => {
          if (observedRevision !== signature() || observer !== observed) return;
            for (const entry of entries)
                if (entry.isIntersecting) {
                    observed.unobserve(entry.target);
                    queue.push({node: entry.target, revision: observedRevision});
                }
            void load();
        });
        observer = observed;
        const selected = editor.model.slide.id;
        const hadFocus = list.contains(document.activeElement);
        list.replaceChildren(...editor.model.slides.map((slide, i) => {
            const thumb = document.createElementNS("http://www.w3.org/2000/svg", "svg");
            thumb.setAttribute("aria-hidden", "true");
            thumb.setAttribute("class", "thumb");
            thumb.setAttribute("data-slide", slide.id);
            const button = h("button", {
                type: "button",
                attrs: { "aria-current": slide.id === selected ? "true" : null, title: "Drag to reorder · right-click for more" },
                on: { click: (event) => {
                        if (pick(slide.id, event)) {
                            paintPicks();
                            editor.templatesChanged?.();
                        }
                        else
                            void editor.switchTo(slide.id);
                    } },
            }, thumb, label(slide, i), tag(slide));
            preview(thumb, slide.id, true);
            return h("li", { class: (slide.hidden ? "skipped" : "") + (picked.has(slide.id) ? " picked" : ""), attrs: { draggable: "true", "data-slide": slide.id } }, button);
        }));
        const current = list.querySelector('[aria-current="true"]');
        current?.scrollIntoView({ block: "nearest" });
        if (hadFocus)
            current?.focus({ preventScroll: true });
    }
    return { render, shift, picks, preview };
}
