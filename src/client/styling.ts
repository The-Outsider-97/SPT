/** The Style section of the inspector: gradients and patterns, stroke details, shadow, glow, reflection and blur, picture
 *  adjustments, masks and blend. Every control sends an ordinary `update_element` for the chosen objects, so each change is one
 *  undoable revision. What the keys mean, and their ranges, are defined by `spt_paint.py`; the server checks every value again. */
import { h, openDialog } from "./kit.js";
import { FORMAT_CATEGORIES, formatCategories, formatTargets, planFormat, type FormatSource } from "./format-attributes.js";
import type { Editor, Item, Op } from "./types.js";

type Paint = { type: string; angle?: number; cx?: number; cy?: number; r?: number; stops?: { id: string; offset: number; color: string; opacity?: number }[];
  pattern?: string; fore?: string; back?: string; size?: number };
const HEX = /^#[0-9a-f]{6}/i;
const hexOf = (value: unknown, fallback: string): string => (typeof value === "string" && HEX.test(value) ? value.slice(0, 7) : fallback);
const num = (value: unknown, fallback: number): number => (typeof value === "number" && Number.isFinite(value) ? value : fallback);
const clamp = (v: number, low: number, high: number) => Math.min(high, Math.max(low, v));

/** A colour a little lighter or darker: the second stop of a new gradient. */
export function shade(color: string, amount: number): string {
  const part = (i: number) => clamp(Math.round(parseInt(color.slice(i, i + 2), 16) + 255 * amount), 0, 255).toString(16).padStart(2, "0");
  return "#" + part(1) + part(3) + part(5);
}
const mixHex = (a: string, b: string): string => "#" + [1, 3, 5].map((i) => Math.round((parseInt(a.slice(i, i + 2), 16) + parseInt(b.slice(i, i + 2), 16)) / 2).toString(16).padStart(2, "0")).join("");

export const DEFAULTS = {
  shadow: { x: 0, y: 4, blur: 8, color: "#000000", opacity: 0.35, inset: false },
  glow: { radius: 8, color: "#ffd24a", opacity: 0.6 },
  reflection: { opacity: 0.35, gap: 2, size: 0.5 },
  blur: { radius: 4 },
} as const;

/** The paint a person gets when they choose a kind: built from the colour they have, so nothing jumps. */
export function newPaint(kind: string, base: string, previous?: Paint): Paint {
  if (kind === "pattern") return { type: "pattern", pattern: "stripes", fore: shade(base, -0.25), back: base, size: 12, angle: 45 };
  const stops = previous?.stops?.length ? previous.stops : [{ id: "s1", offset: 0, color: base }, { id: "s2", offset: 1, color: shade(base, -0.3) }];
  return kind === "radial" ? { type: "radial", cx: 0.5, cy: 0.5, r: 0.5, stops } : { type: "linear", angle: 90, stops };
}

export function stylePanel(editor: Editor, host: HTMLElement) {
  const own = (item: Item): Record<string, any> => ({ ...item.style });
  const shown = (item: Item): Record<string, any> => (editor.model.scene.commands.find((c) => c.id === item.id)?.style ?? item.style) as Record<string, any>;

  /** Change the style of every chosen object that can change: `patch` sets keys; a key set to null is removed. */
  function change(patch: (style: Record<string, any>, item: Item) => void): Promise<void> {
    const selected = editor.chosen(), generation = editor.model.generation, slide = editor.model.slide.id;
    if (!selected.length) return Promise.resolve();
    const reason = formatTargets(selected[0]!.kind, selected);
    if (reason || editor.model.read_only) { editor.message(reason ?? "This presentation is read-only.", true); return Promise.resolve(); }
    const ids = new Set(selected.map(o => o.id));
    return editor.edit(() => {
      if (editor.model.generation !== generation || editor.model.slide.id !== slide) throw Error("The selected slide changed.");
      const targets = editor.model.slide.elements.filter(o => ids.has(o.id));
      const denied = targets.length !== ids.size ? "An object no longer exists." : formatTargets(selected[0]!.kind, targets);
      if (denied) throw Error(denied);
      return targets.map(o => {
        const style = own(o);
        patch(style, o);
        for (const k of Object.keys(style)) if (style[k] === null) delete style[k];
        return { op: "update_element", element_id: o.id, updates: { style } };
      });
    });
  }
  const set = (key: string, value: unknown) => change((s) => { s[key] = value; });

  const label = (text: string, input: HTMLElement, wide = false) => h("label", { class: "field" + (wide ? " wide" : "") }, text, input);
  function number(text: string, value: number, min: number, max: number, step: number, apply: (v: number) => void, locked: boolean, percent = false): HTMLElement {
    const input = h("input", { type: "number", min, max, step, value: String(percent ? Math.round(value * 100) : Math.round(value * 1000) / 1000), disabled: locked,
      on: { change: () => { const v = Number(input.value); if (input.value !== "" && Number.isFinite(v)) apply(clamp(percent ? v / 100 : v, min / (percent ? 100 : 1), max / (percent ? 100 : 1))); } } });
    return label(text, input);
  }
  function colour(text: string, value: string, apply: (v: string) => void, locked: boolean): HTMLElement {
    const input = h("input", { type: "color", value, disabled: locked, on: { change: () => apply(input.value) } });
    return label(text, input);
  }
  function choice(text: string, value: string, options: [string, string][], apply: (v: string) => void, locked: boolean): HTMLElement {
    const input = h("select", { disabled: locked, "aria-label": text, on: { change: () => apply(input.value) } }, ...options.map(([v, t]) => h("option", { value: v, text: t, selected: v === value })));
    return label(text, input);
  }
  const section = (title: string, ...children: (HTMLElement | null)[]) =>
    h("details", { class: "style-block", open: true }, h("summary", { text: title }), h("div", { class: "field-grid" }, ...children.filter(Boolean) as HTMLElement[]));

  function fillControls(o: Item, style: Record<string, any>, locked: boolean): HTMLElement {
    const paint = style["fill_paint"] as Paint | undefined;
    const kind = !paint ? "solid" : paint.type === "pattern" ? "pattern" : paint.type;
    const base = hexOf(style["fill"], "#427865");
    const rows: HTMLElement[] = [choice("Fill", kind, [["solid", "Solid"], ["linear", "Linear gradient"], ["radial", "Radial gradient"], ["pattern", "Pattern"]], (v) => {
      if (v === "solid") return void change((s) => { delete s["fill_paint"]; s["fill"] = hexOf(paint?.stops?.[0]?.color ?? paint?.fore, base); });
      void change((s) => { s["fill_paint"] = newPaint(v, hexOf(s["fill"] ?? base, base), s["fill_paint"]); delete s["fill"]; });
    }, locked)];
    const edit = (apply: (p: Paint) => void) => change((s) => { const p = JSON.parse(JSON.stringify(s["fill_paint"] ?? paint)) as Paint; apply(p); s["fill_paint"] = p; });
    if (paint?.type === "linear") rows.push(number("Angle °", num(paint.angle, 90), -3600, 3600, 1, (v) => void edit((p) => { p.angle = v; }), locked));
    if (paint?.type === "radial") rows.push(
      number("Centre x %", num(paint.cx, .5), -100, 200, 1, (v) => void edit((p) => { p.cx = v; }), locked, true),
      number("Centre y %", num(paint.cy, .5), -100, 200, 1, (v) => void edit((p) => { p.cy = v; }), locked, true),
      number("Radius %", num(paint.r, .5), 0, 400, 1, (v) => void edit((p) => { p.r = v; }), locked, true));
    if (paint?.type === "pattern") rows.push(
      choice("Pattern", paint.pattern ?? "stripes", [["stripes", "Stripes"], ["dots", "Dots"], ["grid", "Grid"], ["checks", "Checks"]], (v) => void edit((p) => { p.pattern = v; }), locked),
      colour("Ink", hexOf(paint.fore, "#1f2937"), (v) => void edit((p) => { p.fore = v; }), locked),
      colour("Background", hexOf(paint.back, "#ffffff"), (v) => void edit((p) => { p.back = v; }), locked),
      number("Size", num(paint.size, 12), 2, 200, 1, (v) => void edit((p) => { p.size = v; }), locked),
      number("Angle °", num((paint as any).angle, 45), -360, 360, 1, (v) => void edit((p) => { (p as any).angle = v; }), locked));
    if (paint?.stops) {
      const list = h("div", { class: "stops", role: "group", "aria-label": "Colour stops" });
      paint.stops.forEach((stop, index) => list.append(h("div", { class: "stop-row" },
        h("input", { type: "color", value: hexOf(stop.color, "#808080"), disabled: locked, "aria-label": `Stop ${index + 1} colour`, on: { change: (e) => void edit((p) => { p.stops![index]!.color = (e.target as HTMLInputElement).value; }) } }),
        h("input", { type: "number", min: 0, max: 100, step: 1, value: String(Math.round(stop.offset * 100)), disabled: locked, "aria-label": `Stop ${index + 1} position %`,
          on: { change: (e) => void edit((p) => { p.stops![index]!.offset = clamp(Number((e.target as HTMLInputElement).value) / 100, 0, 1); p.stops!.sort((a, b) => a.offset - b.offset); }) } }),
        h("input", { type: "number", min: 0, max: 100, step: 5, value: String(Math.round(num(stop.opacity, 1) * 100)), disabled: locked, "aria-label": `Stop ${index + 1} opacity %`,
          on: { change: (e) => void edit((p) => { p.stops![index]!.opacity = clamp(Number((e.target as HTMLInputElement).value) / 100, 0, 1); }) } }),
        h("button", { class: "btn small", type: "button", text: "Remove", disabled: locked || paint.stops!.length <= 2, "aria-label": `Remove stop ${index + 1}`,
          on: { click: () => void edit((p) => { p.stops!.splice(index, 1); }) } }))));
      list.append(h("button", { class: "btn small", type: "button", text: "Add stop", disabled: locked || paint.stops.length >= 16, on: { click: () => void edit((p) => {
        const stops = p.stops!, at = Math.max(0, stops.length - 2), a = stops[at]!, b = stops[at + 1]!;
        let n = stops.length + 1; while (stops.some((s) => s.id === "s" + n)) n++;
        stops.splice(at + 1, 0, { id: "s" + n, offset: (a.offset + b.offset) / 2, color: mixHex(hexOf(a.color, "#808080"), hexOf(b.color, "#808080")) });
      }) } }));
      rows.push(h("div", { class: "field wide" }, h("span", { text: "Stops: colour, position %, opacity %" }), list));
    }
    rows.push(number("Fill opacity %", num(style["fill_opacity"], 1), 0, 100, 5, (v) => void set("fill_opacity", v >= 1 ? null : v), locked, true));
    return section("Fill", ...rows);
  }

  function strokeControls(style: Record<string, any>, locked: boolean): HTMLElement {
    const dash = typeof style["stroke_dash"] === "string" ? style["stroke_dash"] : Array.isArray(style["stroke_dash"]) ? "custom" : "solid";
    return section("Stroke style",
      number("Stroke opacity %", num(style["stroke_opacity"], 1), 0, 100, 5, (v) => void set("stroke_opacity", v >= 1 ? null : v), locked, true),
      choice("Dash", dash, [["solid", "Solid"], ["dash", "Dashed"], ["dot", "Dotted"], ["dashdot", "Dash-dot"], ["longdash", "Long dash"], ...(dash === "custom" ? [["custom", "Custom"] as [string, string]] : [])],
        (v) => void set("stroke_dash", v === "solid" ? null : v === "custom" ? style["stroke_dash"] : v), locked),
      choice("Join", style["stroke_join"] ?? "miter", [["miter", "Sharp"], ["round", "Round"], ["bevel", "Bevel"]], (v) => void set("stroke_join", v === "miter" ? null : v), locked),
      choice("Ends", style["stroke_cap"] ?? "butt", [["butt", "Flat"], ["round", "Round"], ["square", "Square"]], (v) => void set("stroke_cap", v === "butt" ? null : v), locked));
  }

  /** A switch that adds or removes an effect, and its numbers once it is on. */
  function effect(title: string, key: keyof typeof DEFAULTS, style: Record<string, any>, locked: boolean, fields: [string, string, number, number, number, boolean?][], extra: HTMLElement[] = []): HTMLElement {
    const value = style[key] as Record<string, any> | undefined;
    const on = h("input", { type: "checkbox", checked: !!value, disabled: locked, on: { change: () => void set(key, on.checked ? { ...DEFAULTS[key] } : null) } });
    const body: HTMLElement[] = [h("label", { class: "switch wide" }, on, h("span", { text: title }))];
    if (value) {
      for (const [field, text, min, max, step, percent] of fields) body.push(number(text, num(value[field], (DEFAULTS[key] as any)[field]), min, max, step,
        (v) => void change((s) => { s[key] = { ...s[key], [field]: v }; }), locked, percent));
      body.push(...extra.map((make) => make));
    }
    return h("div", { class: "effect-block" }, ...body);
  }

  function effectControls(style: Record<string, any>, locked: boolean): HTMLElement {
    const shadow = style["shadow"] as Record<string, any> | undefined;
    const colourOf = (key: keyof typeof DEFAULTS, fallback: string) => colour("Colour", hexOf(style[key]?.color, fallback), (v) => void change((s) => { s[key] = { ...s[key], color: v }; }), locked);
    return section("Effects",
      effect("Shadow", "shadow", style, locked, [["x", "Across", -500, 500, 1], ["y", "Down", -500, 500, 1], ["blur", "Blur", 0, 200, 1], ["opacity", "Strength %", 0, 100, 5, true]],
        shadow ? [colourOf("shadow", "#000000"), h("label", { class: "switch wide" }, h("input", { type: "checkbox", checked: shadow["inset"] === true, disabled: locked,
          on: { change: (e) => void change((s) => { s["shadow"] = { ...s["shadow"], inset: (e.target as HTMLInputElement).checked }; }) } }), h("span", { text: "Inside the shape" }))] : []),
      effect("Glow", "glow", style, locked, [["radius", "Size", 0, 100, 1], ["opacity", "Strength %", 0, 100, 5, true]], style["glow"] ? [colourOf("glow", "#ffd24a")] : []),
      effect("Reflection", "reflection", style, locked, [["opacity", "Strength %", 0, 100, 5, true], ["gap", "Gap", 0, 200, 1], ["size", "Height %", 5, 100, 5, true]]),
      effect("Blur", "blur", style, locked, [["radius", "Radius", 0, 100, 1]]),
      choice("Blend with what is behind", style["blend"] ?? "normal", [["normal", "Normal"], ["multiply", "Multiply"], ["screen", "Screen"], ["overlay", "Overlay"], ["darken", "Darken"], ["lighten", "Lighten"]],
        (v) => void set("blend", v === "normal" ? null : v), locked));
  }

  function pictureControls(style: Record<string, any>, locked: boolean): HTMLElement {
    const adjust = (style["adjust"] ?? {}) as Record<string, number>;
    const one = (field: string, text: string, low: number, high: number) => number(text, num(adjust[field], 0), low, high, 5, (v) => void change((s) => {
      const next = { ...(s["adjust"] ?? {}), [field]: v };
      if (!next[field]) delete next[field];
      s["adjust"] = Object.keys(next).length ? next : null;
    }), locked, true);
    return section("Picture",
      one("brightness", "Brightness %", -100, 100), one("contrast", "Contrast %", -100, 100), one("saturation", "Colour %", -100, 100), one("grayscale", "Grayscale %", 0, 100),
      choice("Shape", style["mask"]?.shape ?? "none", [["none", "Rectangle"], ["ellipse", "Ellipse"], ["rounded", "Rounded"], ["diamond", "Diamond"], ["triangle", "Triangle"], ["hexagon", "Hexagon"]],
        (v) => void set("mask", v === "none" ? null : { shape: v }), locked));
  }

  /** Multi-selection only exposes fields that can safely apply one explicit value without replacing unrelated styles. */
  function multi(items: Item[]): HTMLElement {
    const kind = items[0]!.kind, denied = formatTargets(kind, items);
    if (denied || editor.model.read_only) return h("p", { class: "muted", text: denied ?? "This presentation is read-only." });
    const styles = items.map(shown);
    const same = (key: string, fallback: unknown) => {
      const values = styles.map(style => style[key] ?? fallback);
      return values.every(v => JSON.stringify(v) === JSON.stringify(values[0])) ? values[0] : undefined;
    };
    const numberField = (name: string, key: string, fallback: number, min: number, max: number, factor = 1) => {
      const value = same(key, fallback);
      const box = h("input", { type: "number", min, max, step: "any", value: typeof value === "number" ? String(value * factor) : "",
        placeholder: value === undefined ? "Mixed" : "", attrs: { "aria-label": name + (value === undefined ? " (mixed)" : "") },
        on: { change: () => { if (box.value !== "" && box.checkValidity()) void set(key, Number(box.value) / factor); else if (box.value !== "") { box.reportValidity(); } } } });
      return label(name + (value === undefined ? " · Mixed" : ""), box);
    };
    const colourField = (name: string, key: string, fallback: string) => {
      const value = same(key, fallback);
      const box = h("input", { type: "color", value: hexOf(value, fallback), attrs: { "aria-label": name + (value === undefined ? " (mixed)" : "") },
        on: { change: () => void change(style => { style[key] = box.value; if (key === "fill") delete style["fill_paint"]; }) } });
      return label(name + (value === undefined ? " · Mixed" : ""), box);
    };
    const fields = [numberField("Opacity %", "opacity", 1, 0, 100, 100)];
    if (["text", "shape"].includes(kind)) fields.push(numberField("Font size (pt)", "font_size", 24, 1, 1000), colourField("Text colour", "color", "#111827"));
    if (kind === "shape") fields.push(colourField("Solid fill", "fill", "#427865"), colourField("Stroke colour", "stroke", "#26394a"), numberField("Stroke width (pt)", "stroke_width", 1, 0, 1000));
    return h("div", {}, h("p", { class: "muted", text: items.length + " selected · Mixed values are marked. Changes preserve unrelated attributes." }), section("Shared formatting", ...fields));
  }

  /** Rebuild from the chosen object(s), without presenting a first object's value as a shared value. */
  function panel(): void {
    const chosen = editor.chosen();
    const o = chosen[0];
    host.hidden = !o || o.kind === "group" || o.kind === "connector";
    if (host.hidden || !o) return host.replaceChildren();
    if (chosen.length > 1) { host.replaceChildren(multi(chosen)); return; }
    const locked = o.locked || o.edit_hidden === true || o.visible === false || editor.model.read_only === true, style = shown(o);
    const parts: HTMLElement[] = [];
    if (o.kind === "shape") parts.push(fillControls(o, style, locked), strokeControls(style, locked));
    if (o.kind === "image") parts.push(pictureControls(style, locked));
    parts.push(effectControls(style, locked));
    host.replaceChildren(...parts);
  }
  return { panel };
}


/** Session-local format source; never stores document content or invokes an agent. */
export function formatTools(editor: Editor, blocked: () => string | undefined, refresh: () => void) {
  let copied: { generation: string; name: string; authored: FormatSource; resolved: FormatSource } | undefined;
  function copyReason(): string | undefined {
    const items = editor.chosen(), item = items[0];
    return blocked() || (items.length !== 1 || !item || !formatCategories(item.kind).length || item.edit_hidden || item.visible === false
      ? "Select one visible object with supported formatting." : undefined);
  }
  function applyReason(reset = false): string | undefined {
    const denied = blocked();
    if (denied) return denied;
    if (editor.model.read_only) return "This presentation is read-only.";
    if (!reset && (!copied || copied.generation !== editor.model.generation)) return "Copy formatting from this presentation first.";
    const targets = editor.chosen(), kind = reset ? targets[0]?.kind ?? "" : copied!.authored.kind;
    return formatTargets(kind, targets, reset ? undefined : copied!.authored.id) ||
      (!formatCategories(kind).length ? "No supported formatting categories." : undefined);
  }
  function copy(): void {
    const reason = copyReason();
    if (reason) { editor.message(reason, true); return; }
    const item = editor.chosen()[0]!;
    const record = (style: Record<string, unknown>): FormatSource => ({ id: item.id, kind: item.kind, style: structuredClone(style) });
    const resolved = editor.model.scene.commands.find(c => c.id === item.id)?.style ?? item.style;
    copied = { generation: editor.model.generation, name: item.name, authored: record(item.style), resolved: record(resolved) };
    editor.message("Copied formatting from " + item.name + ". Select compatible targets, then Apply formatting.");
    refresh();
  }
  function show(reset = false): void {
    const reason = applyReason(reset);
    if (reason) { editor.message(reason, true); return; }
    const generation = editor.model.generation, revision = editor.model.revision, slide = editor.model.slide.id;
    const source = copied, targets = editor.chosen(), ids = new Set(targets.map(o => o.id));
    const categories = formatCategories(targets[0]!.kind);
    const fields = categories.map(key => ({ key, box: h("input", { type: "checkbox", checked: true }) }));
    const keep = h("input", { type: "checkbox", checked: true });
    const detail = h("p", { class: "muted", attrs: { role: "status" } });
    openDialog({ title: reset ? "Reset formatting to inherited values" : "Apply copied formatting", size: "normal",
      body: [h("p", { text: (reset ? "Reset overrides on " : "Copy from “" + source!.name + "” to ") + targets.length + " selected object(s)." }),
        h("p", { class: "muted", text: "Text runs, content, geometry, identity, data sources, links and animation tracks are unchanged. Object text defaults may be overridden by existing rich-text runs." }),
        ...fields.map(({key, box}) => h("label", { class: "format-choice" }, box, FORMAT_CATEGORIES[key].label)),
        reset ? null : h("label", { class: "format-choice" }, keep, "Keep authored overrides and theme tokens (unchecked: copy resolved appearance)"),
        detail],
      actions: [{ label: reset ? "Reset" : "Apply", kind: "primary", run: async () => {
        if (editor.model.generation !== generation || editor.model.slide.id !== slide || editor.model.revision !== revision) {
          detail.textContent = "The presentation changed. Reopen this dialog."; return undefined;
        }
        const allowed = applyReason(reset);
        if (allowed || editor.chosen().length !== ids.size || editor.chosen().some(o => !ids.has(o.id))) {
          detail.textContent = allowed ?? "The selection changed. Reopen this dialog."; return undefined;
        }
        const chosen = fields.filter(f => f.box.checked).map(f => f.key);
        if (!chosen.length) { detail.textContent = "Select at least one formatting category."; return undefined; }
        const plan = () => planFormat(reset ? null : keep.checked ? source!.authored : source!.resolved, editor.model.slide.elements.filter(o => ids.has(o.id)), chosen);
        const operations = plan();
        if (!operations.length) { detail.textContent = "The selected formatting already matches."; return undefined; }
        await editor.edit(() => {
          if (editor.model.generation !== generation || editor.model.slide.id !== slide || editor.model.revision !== revision) throw Error("The presentation changed.");
          return plan();
        });
        if (editor.model.generation !== generation || editor.model.revision === revision) { detail.textContent = "Formatting was not applied. See the editor status for details."; return undefined; }
        return true;
      } }] });
  }
  return { copy, apply: () => show(false), reset: () => show(true), copyReason, applyReason: () => applyReason(false), resetReason: () => applyReason(true) };
}
