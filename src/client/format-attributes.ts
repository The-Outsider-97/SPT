/** Explicit, bounded format copying. Never copies payload, identity, actions, or animation tracks. */
export const FORMAT_CATEGORIES = {
  text: { label: "Object text defaults", keys: ["font_family", "font_weight", "font_size", "bold", "italic", "underline", "strike", "color", "align", "vertical_align", "line_spacing", "paragraph_spacing", "letter_spacing", "padding", "wrap"], kinds: ["text", "shape"] },
  paint: { label: "Fill and paint", keys: ["fill", "fill_paint", "fill_opacity"], kinds: ["shape"] },
  stroke: { label: "Stroke", keys: ["stroke", "stroke_width", "stroke_opacity", "stroke_dash", "stroke_join", "stroke_cap"], kinds: ["shape", "connector"] },
  effects: { label: "Effects and opacity", keys: ["opacity", "shadow", "glow", "reflection", "blur", "blend"], kinds: ["text", "shape", "image", "chart", "table", "diagram", "equation", "sdrw", "sgeo"] },
  picture: { label: "Picture adjustments", keys: ["adjust", "mask"], kinds: ["image"] },
} as const;
export type FormatCategory = keyof typeof FORMAT_CATEGORIES;
export interface FormatObject {
  id: string; kind: string; locked: boolean; edit_hidden?: boolean; visible?: boolean; style: Record<string, unknown>;
}
export interface FormatSource { id: string; kind: string; style: Record<string, unknown> }
export function formatCategories(kind: string): FormatCategory[] {
  return (Object.keys(FORMAT_CATEGORIES) as FormatCategory[]).filter(key => (FORMAT_CATEGORIES[key].kinds as readonly string[]).includes(kind));
}
export function formatTargets(sourceKind: string, targets: readonly FormatObject[], sourceId?: string): string | undefined {
  if (!targets.length) return "Select compatible target objects.";
  if (new Set(targets.map(o => o.id)).size !== targets.length) return "Targets must be distinct.";
  if (targets.some(o => o.id === sourceId)) return "Exclude the source object from the targets.";
  if (targets.some(o => o.locked || o.edit_hidden || o.visible === false)) return "Locked or hidden objects cannot be formatted by this operation.";
  if (targets.some(o => o.kind !== sourceKind)) return "All targets must have the same object kind as the source.";
  return undefined;
}
/** An omitted override means inherit the target's own theme/layout. All targets validate before any operation is emitted. */
export function planFormat(source: FormatSource | null, targets: readonly FormatObject[], categories: readonly FormatCategory[]): Record<string, unknown>[] {
  const kind = source?.kind ?? targets[0]?.kind ?? "";
  const reason = formatTargets(kind, targets, source?.id);
  if (reason) throw Error(reason);
  const allowed = new Set(formatCategories(kind));
  if (!categories.length || new Set(categories).size !== categories.length || categories.some(c => !allowed.has(c))) throw Error("Choose compatible format categories.");
  const keys = categories.flatMap(c => [...FORMAT_CATEGORIES[c].keys]);
  return targets.flatMap(target => {
    const style = structuredClone(target.style);
    for (const key of keys) {
      if (source && Object.hasOwn(source.style, key)) style[key] = structuredClone(source.style[key]);
      else delete style[key];
    }
    return JSON.stringify(style) === JSON.stringify(target.style) ? [] : [{ op: "update_element", element_id: target.id, updates: { style } }];
  });
}
