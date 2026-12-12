export function clipboard(editor) {
    const send = (path, body, note) => {
        void editor.edit();
        return editor.enqueue(async () => {
            const next = await editor.api.post(path, { ...editor.version(), ...body() });
            if (next.selected_objects)
                editor.select(next.selected_objects);
            editor.render(next);
            editor.message(note(next));
        });
    };
    const take = (slide, ids, cut) => send("/copy", () => ({ slide, element_ids: ids, cut, view: editor.model.slide.id }), (s) => `${cut ? "Cut" : "Copied"} ${s.clipboard?.kind === "slide" ? "the slide" : s.clipboard?.label ?? ""}`);
    return {
        copySlide: (slide, cut = false) => take(slide, undefined, cut),
        copyContents: (slide) => take(slide, "all", false),
        copyObjects: (cut = false) => editor.selection.size ? take(editor.model.slide.id, [...editor.selection], cut) : Promise.resolve(),
        /** A copied slide goes after `slide`; copied objects go onto it. */
        paste: (slide = editor.model.slide.id) => send("/paste", () => ({ slide }), () => "Pasted"),
        duplicateObjects() {
            if (!editor.selection.size)
                return Promise.resolve();
            const ids = [...editor.selection];
            return send("/paste", () => ({ slide: editor.model.slide.id, duplicate: ids }), () => "Duplicated");
        },
    };
}
