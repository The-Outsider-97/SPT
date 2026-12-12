/** Copy, cut, paste and duplicate. The copy is held by the local SPT process, so it can be pasted on another slide or
 *  into another presentation opened in the same window. */
import type { Editor, State } from "./types.js";

export function clipboard(editor: Editor) {
  const send = (path: string, body: () => Record<string, unknown>, note: (state: State) => string) => {
    void editor.edit();
    return editor.enqueue(async () => {
      const next = await editor.api.post<State>(path, { ...editor.version(), ...body() });
      if (next.selected_objects) editor.select(next.selected_objects);
      editor.render(next);
      editor.message(note(next));
    });
  };
  const take = (slide: string, ids: string[] | "all" | undefined, cut: boolean) =>
    send("/copy", () => ({ slide, element_ids: ids, cut, view: editor.model.slide.id }),
      (s) => `${cut ? "Cut" : "Copied"} ${s.clipboard?.kind === "slide" ? "the slide" : s.clipboard?.label ?? ""}`);
  return {
    copySlide: (slide: string, cut = false) => take(slide, undefined, cut),
    copyContents: (slide: string) => take(slide, "all", false),
    copyObjects: (cut = false) =>
      editor.selection.size ? take(editor.model.slide.id, [...editor.selection], cut) : Promise.resolve(),
    /** A copied slide goes after `slide`; copied objects go onto it. */
    paste: (slide: string = editor.model.slide.id) => send("/paste", () => ({ slide }), () => "Pasted"),
    duplicateObjects(): Promise<void> {
      if (!editor.selection.size) return Promise.resolve();
      const ids = [...editor.selection];
      return send("/paste", () => ({ slide: editor.model.slide.id, duplicate: ids }), () => "Duplicated");
    },
  };
}
export type Clipboard = ReturnType<typeof clipboard>;
