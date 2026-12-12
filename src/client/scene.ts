/** Both screens draw the same compiled native scene. Document strings become text nodes, never markup. */
import { h, s } from "./kit.js";

export interface Bounds { x: number; y: number; width: number; height: number }
export interface Style { [key: string]: any }
export interface Command {
  id: string; kind: string; name?: string; bounds: Bounds; style: Style; payload: any;
  /** The visible share counted from the left and the top (negative: from the right or bottom), while an effect wipes. */
  reveal?: [number, number];
  transform: { rotation: number; skew_x: number; skew_y: number; scale_x: number; scale_y: number };
  accessibility: { alt_text?: string | null }; action?: { slide_id?: string } | null;
}
export interface Scene { canvas: { width: number; height: number }; background: { fill?: string }; commands: Command[] }
/** The share cut from each side of a picture, and its own width over height. */
export interface Crop { left: number; top: number; right: number; bottom: number; aspect: number }
/** The slide's own look. The editor has it in styles.css; a picture of a slide and the web page need it with them. */
export const SLIDE_CSS = ".slide-text,.slide-placeholder{height:100%;width:100%;overflow:hidden;overflow-wrap:anywhere;white-space:pre-wrap;line-height:1.15;font-family:Arial,sans-serif;color:#172c25}" +
  ".slide-placeholder{color:#444;background:#e8e8e8;font-size:15px;padding:5px}.slide-text p{margin:0}" +
  ".slide-table{border-collapse:collapse;width:100%;font-size:14px;color:#172c25}.slide-table td{border:1px solid #777;padding:3px}";

let assetSource = (id: string): string => "/api/images/" + id;
/** Where pictures come from: the server while editing, embedded data in an export. */
export function setAssetSource(source?: (id: string) => string): void {
  assetSource = source ?? ((id) => "/api/images/" + id);
}

/** Where the kept part of a cropped picture sits in a frame of width × height, following the picture's fit. */
export function shownBox(crop: Crop, fit: string, width: number, height: number): Bounds {
  const aspect = (crop.aspect * (1 - crop.left - crop.right)) / (1 - crop.top - crop.bottom);
  if (fit === "stretch" || !(width > 0) || !(height > 0)) return { x: 0, y: 0, width, height };
  const wider = aspect > width / height, byWidth = fit === "cover" ? !wider : wider;
  const w = byWidth ? width : height * aspect, ht = byWidth ? width / aspect : height;
  return { x: (width - w) / 2, y: (height - ht) / 2, width: w, height: ht };
}

export interface DrawOptions { selection?: Set<string>; activate?: (id: string) => void; gridStep?: number }

export const textOf = (payload: any): string =>
  (payload.paragraphs || []).map((p: any) => (p.runs || []).map((r: any) => r.text || "").join("")).join("\n");
export const notesOf = (notes: any[]): string => notes.map((n) => (typeof n === "string" ? n : (n?.text ?? ""))).join("\n");
export function color(value: unknown, fallback: string): string {
  return typeof value === "string" && /^#(?:[\da-f]{3}|[\da-f]{4}|[\da-f]{6}|[\da-f]{8})$/i.test(value) ? value : fallback;
}
const foreignBox = (width: number, height: number, child: Node): SVGElement => s("foreignObject", { attrs: { width, height } }, child);
const placeholder = (c: Command): SVGElement =>
  foreignBox(c.bounds.width, c.bounds.height, h("div", { class: "slide-placeholder", text: c.accessibility.alt_text || c.kind }));

function styleText(node: HTMLElement, style: Style = {}): void {
  if (Number.isFinite(style["font_size"]) && style["font_size"] > 0) node.style.fontSize = style["font_size"] + "px";
  if (style["color"]) node.style.color = color(style["color"], "#172c25");
  if (style["bold"] === true) node.style.fontWeight = "bold";
  if (style["italic"] === true) node.style.fontStyle = "italic";
  if (["left", "center", "right", "justify"].includes(style["align"])) node.style.textAlign = style["align"];
}

function content(c: Command): SVGElement {
  const { width, height } = c.bounds;
  const { payload, style } = c;
  if (c.kind === "text") {
    const body = h("div", { class: "slide-text" });
    styleText(body, style);
    for (const paragraph of payload.paragraphs) {
      const p = h("p");
      styleText(p, paragraph.style);
      for (const run of paragraph.runs || []) {
        const span = h("span", { text: run.text });
        styleText(span, run.style);
        p.append(span);
      }
      body.append(p);
    }
    return foreignBox(width, height, body);
  }
  if (c.kind === "shape") {
    const paints = { fill: color(style["fill"], "#427865"), stroke: color(style["stroke"], "none") };
    if (payload.shape === "ellipse") return s("ellipse", { attrs: { cx: width / 2, cy: height / 2, rx: width / 2, ry: height / 2, ...paints } });
    if (payload.shape === "triangle") return s("polygon", { attrs: { points: `${width / 2},0 ${width},${height} 0,${height}`, ...paints } });
    if (!payload.shape || payload.shape === "rectangle") return s("rect", { attrs: { width, height, ...paints } });
  }
  if (c.kind === "image" && /^sha256-[a-f\d]{64}$/.test(payload.asset_id)) {
    const fit: Record<string, string> = { cover: "xMidYMid slice", stretch: "none", contain: "xMidYMid meet" };
    const crop = payload.crop as Crop | undefined;
    // A cropped picture is drawn on a 1000 × 1000 sheet, of which a window shows the kept part.
    const node = s("image", { attrs: { width: crop ? 1000 : width, height: crop ? 1000 : height, href: assetSource(payload.asset_id), preserveAspectRatio: crop ? "none" : fit[payload.fit] || "xMidYMid meet" } });
    node.addEventListener("error", () => node.replaceWith(placeholder(c)), { once: true });
    if (!crop) return node;
    const box = shownBox(crop, payload.fit || "contain", width, height);
    const view = [crop.left, crop.top, 1 - crop.left - crop.right, 1 - crop.top - crop.bottom].map((v) => v * 1000).join(" ");
    return s("svg", { attrs: { width, height, overflow: "hidden" } },
      s("svg", { attrs: { ...box, viewBox: view, preserveAspectRatio: "none", overflow: "hidden" } }, node));
  }
  if (c.kind === "table") {
    const table = h("table", { class: "slide-table" });
    for (const row of payload.rows) {
      const tr = table.insertRow();
      for (const value of row) tr.insertCell().textContent = typeof value === "object" ? value?.text || "" : String(value);
    }
    return foreignBox(width, height, table);
  }
  return placeholder(c);
}

/** An object's content with its opacity, cut to the revealed part. */
function body(c: Command): SVGElement {
  const opacity = Number.isFinite(c.style["opacity"]) ? Math.min(1, Math.max(0, c.style["opacity"])) : 1;
  let inner = content(c);
  if (c.reveal) {
    const part = (share: number, size: number): [number, number] => [share < 0 ? size * (1 + share) : 0, size * Math.min(1, Math.abs(share))];
    const [x, width] = part(c.reveal[0], c.bounds.width), [y, height] = part(c.reveal[1], c.bounds.height);
    inner = s("svg", { attrs: { x, y, width, height, viewBox: `${x} ${y} ${width} ${height}`, overflow: "hidden" } }, inner);
  }
  return s("g", { attrs: { opacity, "data-body": "" } }, inner);
}
export const place = (c: Command, { x, y }: Bounds): string => {
  const t = c.transform;
  return `translate(${x} ${y}) rotate(${t.rotation}) skewX(${t.skew_x}) skewY(${t.skew_y}) scale(${t.scale_x} ${t.scale_y})`;
};

/** Show a drawn object at another size and place while a handle is being dragged. */
export function resizeNode(node: SVGGElement, command: Command, bounds: Bounds): void {
  const sized = { ...command, bounds };
  node.setAttribute("transform", place(command, bounds));
  for (const box of node.querySelectorAll(":scope > rect")) {
    box.setAttribute("width", String(bounds.width));
    box.setAttribute("height", String(bounds.height));
  }
  const image = node.querySelector("image");
  if (image && !command.payload.crop) {   // the same element, so the picture is not fetched again
    image.setAttribute("width", String(bounds.width));
    image.setAttribute("height", String(bounds.height));
  } else node.querySelector(":scope > [data-body]")?.replaceWith(body(sized));
}

export function draw(scene: Scene, { selection, activate, gridStep }: DrawOptions = {}): SVGGElement {
  const { width: cw, height: ch } = scene.canvas;
  const layer = s("g");
  layer.append(s("rect", { attrs: { width: cw, height: ch, fill: color(scene.background.fill, "#ffffff") } }));
  if (selection && gridStep) {
    layer.append(
      s("pattern", { attrs: { id: "spt-grid", width: gridStep, height: gridStep, patternUnits: "userSpaceOnUse" } },
        s("circle", { attrs: { cx: 1, cy: 1, r: 0.9, fill: "#555" } })),
      s("rect", { attrs: { width: cw, height: ch, fill: "url(#spt-grid)", opacity: 0.4, "pointer-events": "none" } }),
    );
  }
  for (const c of scene.commands) {
    const { width, height } = c.bounds;
    const opacity = Number.isFinite(c.style["opacity"]) ? c.style["opacity"] : 1;
    const node = s("g", { attrs: { transform: place(c, c.bounds), "data-object": c.id } },
      s("rect", { attrs: { width, height, fill: "transparent" } }),
      body(c));
    if (selection) {
      node.classList.add("object-hit");
      if (selection.has(c.id)) node.append(s("rect", { attrs: { width, height, class: "selection" } }));
    } else if (activate && c.action && opacity > 0) {
      node.classList.add("show-link");
      node.setAttribute("role", "link");
      node.setAttribute("tabindex", "0");
      node.setAttribute("aria-label", c.accessibility.alt_text || (c.kind === "text" && textOf(c.payload)) || c.name || "Go to linked slide");
      node.addEventListener("click", (e) => { e.stopPropagation(); activate(c.id); });
      node.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" && e.key !== " ") return;
        e.preventDefault();
        e.stopPropagation();
        activate(c.id);
      });
    } else node.setAttribute("pointer-events", "none");
    layer.append(node);
  }
  return layer;
}

export function display(surface: SVGSVGElement, scene: Scene, options: DrawOptions = {}): void {
  surface.setAttribute("viewBox", `0 0 ${scene.canvas.width} ${scene.canvas.height}`);
  surface.replaceChildren(draw(scene, options));
}
