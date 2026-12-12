/** The Assistant section: SLAI's agents read the deck (or a document) and propose; nothing changes until a proposal is applied.
 *  Agent calls run beside the edit queue, so the editor stays usable while an agent loads. Only applying goes through the queue. */
import { ApiError, h, labelled, openDialog, queryString, replace } from "./kit.js";
import type { Editor, State } from "./types.js";

interface Planned { title: string; lines: string[]; notes: string[] }
interface Outline { id: string; name: string; slides: Planned[]; truncated: boolean }
interface Place { slide_id: string; slide_number: number; where: string; element_id: string | null }
interface Issue extends Place { id: string; word: string; message: string; suggestions: string[]; context: [string, string]; locked: boolean }
interface Report { report_id: string; issues: Issue[]; providers: string[]; reason: string | null; truncated: boolean }
interface Finding extends Place { kind: string; preview: string | null }
interface Entry { at: number; kind: string; agent: string; detail: { source?: string; slides?: number; corrections?: number } }
interface Audit { recorded: boolean; reason?: string }
type Applied = State & { audit: Audit; corrected?: number };

const AGENTS: Record<string, string> = { "slai.reader_agent": "Reader Agent", "slai.language_agent": "Language Agent" };

const reasonOf = (e: unknown): string => {
  if (!(e instanceof ApiError)) return e instanceof Error ? e.message : String(e);
  const reason = (e.details as { reason?: string } | undefined)?.reason;
  return reason ? `${e.friendly} (${reason})` : e.friendly;
};

export function assistant(editor: Editor, parts: { output: HTMLElement; language: HTMLSelectElement; show: () => void }) {
  const ignored = new Set<string>();
  let report: Report | null = null;
  let turn = 0; // a slower, older answer never replaces a newer one

  const note = (text: string, error = false) => h("p", { class: error ? "assist-error" : "muted", text });
  const show = (...content: (Node | null)[]) => replace(parts.output, ...content.filter((n): n is Node => Boolean(n)));
  const action = (text: string, run: () => unknown, kind = "") =>
    h("button", { class: `btn small${kind ? " " + kind : ""}`, type: "button", text, on: { click: () => void run() } });

  /** Run one agent task, showing that it is working and then what it found or why it could not. */
  async function ask<T>(working: string, task: () => Promise<T>, done: (result: T) => void): Promise<void> {
    const mine = ++turn;
    parts.show();
    show(note(`${working} The first use of an agent can take a minute.`));
    try {
      await editor.edit();
      await editor.enqueue(async () => {});
      const result = await task();
      if (mine !== turn) return;
      done(result);
      parts.show(); // now that it has its length, bring it into view
    } catch (e) {
      if (mine === turn) show(note(reasonOf(e), true));
      editor.message("The agent could not finish", true);
    }
  }

  /** Go to the slide, and select the object, that a finding is about. */
  async function go(place: Place): Promise<void> {
    if (editor.model.slide.id !== place.slide_id) await editor.switchTo(place.slide_id);
    if (place.element_id && editor.model.slide.object_ids.includes(place.element_id)) {
      editor.select([place.element_id]);
      editor.paintSelection();
    }
    if (place.where === "Speaker notes") document.querySelector<HTMLDetailsElement>("details.notes")!.open = true;
    if (place.where === "Title") document.querySelector<HTMLDetailsElement>("#slideSection")!.open = true;
  }
  const link = (place: Place) =>
    h("button", { class: "assist-link", type: "button", text: `Slide ${place.slide_number} · ${place.where}`, on: { click: () => void go(place) } });

  /* ------------------------------------------------------------------------------------------------- Reader Agent */
  function fromDocument(): void {
    const file = h("input", { type: "file", id: "documentFile", accept: ".docx,.pdf,.md,.txt,.html" });
    const status = h("p", { class: "muted", attrs: { role: "status" } });
    const dialog = openDialog<Outline>({
      title: "Slides from a document", size: "narrow",
      body: [labelled("Document", file, { hint: "Word, PDF, Markdown, text or HTML. The Reader Agent reads it on this computer." }), status],
      actions: [{ label: "Read document", kind: "primary", run: async (): Promise<Outline> => {
        const picked = file.files?.[0];
        if (!picked) throw Error("Choose a document first.");
        status.textContent = "Reading… the first time can take a minute.";
        try {
          return await editor.api.upload<Outline>("/assistant/outline" + queryString({ name: picked.name }), picked);
        } catch (e) {
          status.textContent = "";
          throw Error(reasonOf(e));
        }
      } }],
    });
    void dialog.result.then((outline) => { if (outline) choose(outline); });
  }

  function choose(outline: Outline): void {
    const boxes = outline.slides.map(() => h("input", { type: "checkbox", checked: true }));
    const rows = outline.slides.map((slide, i) =>
      h("label", { class: "assist-planned" }, boxes[i]!,
        h("span", {},
          h("strong", { text: slide.title }),
          h("span", { class: "muted", text: slide.lines.join("\n") }),
          slide.notes.length ? h("em", { class: "muted", text: "The full text is kept in the speaker notes." }) : null)));
    openDialog<true>({
      title: `Slides from ${outline.name}`,
      body: [
        h("p", { text: "Untick what you do not want. The slides go after the current one; one Undo removes them all." }),
        outline.truncated ? h("p", { class: "assist-error", text: "The document is long: only the first 60 slides are listed." }) : null,
        h("div", { class: "assist-outline" }, ...rows),
      ],
      actions: [{ label: "Add slides", kind: "primary", run: async (): Promise<true> => {
        const picks = boxes.flatMap((box, i) => (box.checked ? [i] : []));
        if (!picks.length) throw Error("Tick at least one slide.");
        const added = await apply("/assistant/outline/apply", { outline_id: outline.id, picks }, () => `Added ${picks.length} slide${picks.length === 1 ? "" : "s"} from ${outline.name}`);
        if (!added) throw Error("The slides were not added. The reason is shown in the status bar.");
        return true;
      } }],
    });
  }

  /** Send an accepted proposal through the edit queue; say so if it could not be written to the record. */
  async function apply(path: string, body: Record<string, unknown>, done: (next: Applied) => string): Promise<boolean> {
    await editor.edit();
    let ok = false;
    await editor.enqueue(async () => {
      const next = await editor.api.post<Applied>(path, { ...editor.version(), slide: editor.model.slide.id, ...body });
      editor.select([]);
      editor.render(next);
      editor.message(done(next) + (next.audit.recorded ? "" : ` · not written to the agent record: ${next.audit.reason}`), !next.audit.recorded);
      ok = true;
    });
    return ok;
  }

  /* ----------------------------------------------------------------------------------------------- Language Agent */
  function proofread(): Promise<void> {
    return ask("Checking spelling and grammar.",
      () => editor.api.post<Report>("/assistant/proofread", { ...editor.version(), language: parts.language.value, ignore: [...ignored] }),
      (next) => { report = next; drawReport(); });
  }
  async function correct(fixes: { id: string; replacement: string }[]): Promise<void> {
    const ok = await apply("/assistant/proofread/apply", { report_id: report!.report_id, fixes }, (next) => `Corrected ${next.corrected}`);
    if (ok) await proofread();
    else show(note("The deck changed since it was checked."), action("Check again", proofread));
  }
  function drawReport(): void {
    const { issues, reason, providers, truncated } = report!;
    // Only findings with a single possible answer are fixed together: a first guess among several is often wrong.
    const sure = issues.filter((i) => !i.locked && i.suggestions.length === 1);
    show(
      h("p", { class: "assist-head", text: issues.length ? `${issues.length} to review` : "No spelling or grammar mistakes found." }),
      reason ? note(reason, true) : null,
      truncated ? note("Only the first findings are listed. Fix some and check again.") : null,
      sure.length > 1 ? action(`Fix the ${sure.length} with one suggestion`, () => correct(sure.map((i) => ({ id: i.id, replacement: i.suggestions[0]! })))) : null,
      h("ul", { class: "assist-list" }, ...issues.map((issue) =>
        h("li", {},
          link(issue),
          h("p", {}, issue.context[0], h("mark", { text: issue.word }), issue.context[1]),
          h("p", { class: "muted", text: issue.locked ? `${issue.message} This object is locked.` : issue.message }),
          h("div", { class: "row" },
            ...(issue.locked ? [] : issue.suggestions.slice(0, 3).map((s) => action(s || "(remove)", () => correct([{ id: issue.id, replacement: s }]), "primary"))),
            action("Ignore", () => {
              ignored.add(issue.word.toLowerCase());
              report!.issues = report!.issues.filter((i) => i.word.toLowerCase() !== issue.word.toLowerCase());
              drawReport();
            }, "ghost"))))),
      note(`Checked by: ${providers.join(", ")}. Names and acronyms are mostly left alone.`),
    );
  }

  /* ------------------------------------------------------------------------------------------------ Privacy Agent */
  function privacy(): Promise<void> {
    return ask("Looking for personal data and secrets.",
      () => editor.api.post<{ findings: Finding[]; scanned: number }>("/assistant/privacy", editor.version()),
      ({ findings }) => show(
        h("p", { class: "assist-head", text: findings.length ? `${findings.length} to review before sharing` : "Nothing found." }),
        h("ul", { class: "assist-list" }, ...findings.map((f) =>
          h("li", {}, link(f), h("p", {}, h("strong", { text: f.kind }), f.preview ? ` ${f.preview}` : "")))),
        note("Checked: titles, slide text, speaker notes and image descriptions. Pictures themselves are not read, and names can be missed."),
        action("Check again", privacy),
      ));
  }

  /* --------------------------------------------------------------------------------------------- Provenance Agent */
  function history(): Promise<void> {
    return ask("Reading the record.",
      () => editor.api.get<{ intact: boolean; records: Entry[] }>("/assistant/history"),
      ({ intact, records }) => show(
        h("p", { class: "assist-head", text: "Changes made from agent proposals" }),
        note(intact ? "The record is intact." : "The record has been altered or damaged since it was written.", !intact),
        records.length
          ? h("ul", { class: "assist-list" }, ...records.map((r) =>
            h("li", {},
              h("strong", { text: AGENTS[r.agent] || r.agent }),
              h("p", { text: r.kind === "slides.imported" ? `Added ${r.detail.slides} slides from ${r.detail.source}` : `Corrected ${r.detail.corrections} in the text` }),
              h("p", { class: "muted", text: new Date(r.at * 1000).toLocaleString() }))))
          : note("No agent has changed this deck yet."),
      ));
  }

  show(note("Your SLAI agents run on this computer and only when you press a button. They propose; you decide what changes."));
  return {
    fromDocument, proofread, privacy, history,
    /** A different deck: what was found in the last one no longer applies. */
    reset(): void {
      turn++;
      report = null;
      ignored.clear();
      show(note("Press a button on the Assistant tab."));
    },
  };
}
