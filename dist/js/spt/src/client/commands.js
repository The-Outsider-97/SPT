/** One command dispatcher for registered controls, keyboard bindings and discovery.
 *  Native edits remain in their original handlers; this module owns no deck state. */
import { h, openDialog } from "./kit.js";
export function commandRegistry(contextReason, report) {
    const commands = new Map();
    const recent = [];
    function register(id, run, control, info, unavailable) {
        if (commands.has(id))
            throw Error("Duplicate command: " + id);
        commands.set(id, { id, run, info, reason: () => contextReason() || unavailable?.() ||
                (control?.disabled || control?.hidden ? "Unavailable for the current selection or document." : undefined) });
        if (control)
            control.onclick = () => { execute(id); };
    }
    function execute(id) {
        const command = commands.get(id);
        if (!command)
            throw Error("Unknown command: " + id);
        const reason = command.reason();
        if (reason) {
            report(reason, true);
            return false;
        }
        try {
            const result = command.run();
            void Promise.resolve(result).catch((e) => report(e instanceof Error ? e.message : String(e), true));
            if (command.info) {
                const at = recent.indexOf(id);
                if (at >= 0)
                    recent.splice(at, 1);
                recent.unshift(id);
                recent.splice(12);
            }
            return true;
        }
        catch (e) {
            report(e instanceof Error ? e.message : String(e), true);
            return false;
        }
    }
    /** Search deliberately exposes only opted-in commands and bounded, current-deck navigation resources. */
    function palette(resources, stillCurrent) {
        const query = h("input", { type: "search", placeholder: "Search commands, slides or objects", attrs: { "aria-label": "Search commands, slides or objects", autocomplete: "off" } });
        const category = h("select", { attrs: { "aria-label": "Result category" } }, ...["All", ...new Set([...commands.values()].flatMap(c => c.info ? [c.info.category] : []).concat(resources.map(r => r.category)))].map(c => h("option", { value: c, text: c })));
        const status = h("p", { class: "muted", attrs: { role: "status" } });
        const list = h("div", { class: "command-results", attrs: { role: "group", "aria-label": "Search results" } });
        const body = h("div", { class: "command-palette" }, query, category, status, list);
        const dialog = openDialog({ title: "Command palette", size: "wide", body, focus: () => query, cancelLabel: "Close" });
        function activate(run, reason) {
            const unavailable = !stillCurrent() ? "The active slide or presentation changed. Reopen command search." : reason();
            if (unavailable) {
                status.textContent = unavailable;
                return;
            }
            dialog.close();
            try {
                void Promise.resolve(run()).catch((e) => report(e instanceof Error ? e.message : String(e), true));
            }
            catch (e) {
                report(e instanceof Error ? e.message : String(e), true);
            }
        }
        function render() {
            const terms = query.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
            const matches = (value) => terms.every(t => value.toLowerCase().includes(t));
            const rows = [...commands.values()].filter(c => c.info).sort((a, b) => {
                const rank = (id) => recent.includes(id) ? recent.indexOf(id) : 100;
                return rank(a.id) - rank(b.id);
            }).map(c => ({
                label: c.info.label, category: c.info.category,
                description: [c.info.description, c.info.shortcut].filter(Boolean).join(" · "),
                search: [c.id, c.info.label, c.info.category, c.info.description, c.info.shortcut, c.info.aliases].join(" "),
                run: () => execute(c.id), reason: c.reason,
            })).concat(resources.map(r => ({ ...r, search: [r.label, r.description, r.category].join(" "), reason: r.reason ?? (() => undefined) })));
            const matching = rows.filter(r => (category.value === "All" || r.category === category.value) && matches(r.search));
            const shown = matching.slice(0, 100);
            status.textContent = shown.length + " of " + matching.length + " results. Use Tab or arrow keys, then Enter to activate.";
            list.replaceChildren(...shown.map(row => {
                const why = row.reason();
                return h("button", { type: "button", class: "btn command-result",
                    attrs: { "aria-disabled": why ? "true" : "false" },
                    on: { click: () => activate(row.run, row.reason) } }, h("strong", { text: row.label }), h("span", { class: "muted", text: row.category + (row.description ? " · " + row.description : "") }), why ? h("span", { class: "muted", text: why }) : null);
            }));
        }
        query.addEventListener("input", render);
        category.addEventListener("change", render);
        body.addEventListener("keydown", event => {
            if (event.isComposing || event.keyCode === 229)
                return;
            // A search field with text in it uses Escape to clear itself, which would leave the palette open.
            if (event.key === "Escape") {
                event.preventDefault();
                event.stopPropagation();
                dialog.close();
                return;
            }
            if (!["ArrowDown", "ArrowUp"].includes(event.key))
                return;
            if (event.target === category)
                return;
            const buttons = [...list.querySelectorAll("button")];
            if (!buttons.length)
                return;
            const index = buttons.indexOf(document.activeElement);
            const next = index < 0 ? (event.key === "ArrowDown" ? 0 : buttons.length - 1) : index + (event.key === "ArrowDown" ? 1 : -1);
            event.preventDefault();
            if (next < 0)
                query.focus();
            else
                buttons[Math.min(next, buttons.length - 1)]?.focus();
        });
        render();
    }
    function reason(id) { return commands.get(id)?.reason() ?? (commands.has(id) ? undefined : "Unknown command."); }
    return { register, execute, palette, reason };
}
