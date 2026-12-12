/** Snap lines: the slide's two centre lines and, when they are shown, the margin lines. While something is dragged, a
 *  line it has landed on lights up: light red when the middle of the object is on it, orange-yellow when an edge is. */
import { s } from "./kit.js";
import type { Bounds, Command } from "./scene.js";

export interface Margins { top: number; right: number; bottom: number; left: number; visible: boolean }
/** `axis: "x"` is an upright line at that x; `"y"` a level line at that y. */
export interface Line { axis: "x" | "y"; at: number }
export interface Hit extends Line { how: "core" | "edge" }
/** How close, in screen pixels, counts as meant for the line. */
export const REACH = 6;
const SAME = 0.05;

export function snapLines(canvas: { width: number; height: number }, margins: Margins | null | undefined): Line[] {
  const lines: Line[] = [{ axis: "x", at: canvas.width / 2 }, { axis: "y", at: canvas.height / 2 }];
  if (margins?.visible) {
    lines.push({ axis: "x", at: margins.left }, { axis: "x", at: canvas.width - margins.right },
      { axis: "y", at: margins.top }, { axis: "y", at: canvas.height - margins.bottom });
  }
  return lines;
}

/** The upright rectangle an object occupies on the slide, however it is turned or scaled. */
export function outline(command: Command, bounds: Bounds = command.bounds): Bounds {
  const matrix = new DOMMatrix();
  const t = command.transform;
  matrix.translateSelf(bounds.x, bounds.y).rotateSelf(t.rotation).skewXSelf(t.skew_x).skewYSelf(t.skew_y).scaleSelf(t.scale_x, t.scale_y);
  const corners = [[0, 0], [bounds.width, 0], [bounds.width, bounds.height], [0, bounds.height]]
    .map(([x, y]) => matrix.transformPoint({ x: x!, y: y! }));
  return span(corners.map((p) => p.x), corners.map((p) => p.y));
}
function span(xs: number[], ys: number[]): Bounds {
  const x = Math.min(...xs), y = Math.min(...ys);
  return { x, y, width: Math.max(...xs) - x, height: Math.max(...ys) - y };
}
export const union = (boxes: Bounds[]): Bounds =>
  span(boxes.flatMap((b) => [b.x, b.x + b.width]), boxes.flatMap((b) => [b.y, b.y + b.height]));
export const shifted = (box: Bounds, dx: number, dy: number): Bounds => ({ ...box, x: box.x + dx, y: box.y + dy });

const along = (box: Bounds, axis: "x" | "y"): [number, number] => (axis === "x" ? [box.x, box.width] : [box.y, box.height]);

/** How far to move `box` on each axis to land on the nearest line, if one is within reach. The middle wins a tie. */
export function pull(box: Bounds, lines: Line[], reach: number): { dx?: number; dy?: number } {
  const move = (axis: "x" | "y"): number | undefined => {
    const [start, size] = along(box, axis);
    let best: number | undefined;
    for (const [position] of [[start + size / 2], [start], [start + size]] as [number][]) {   // middle first
      for (const line of lines) {
        const d = line.axis === axis ? line.at - position : Infinity;
        if (Math.abs(d) <= reach && (best === undefined || Math.abs(d) < Math.abs(best) - SAME)) best = d;
      }
    }
    return best;
  };
  const dx = move("x"), dy = move("y");
  return { ...(dx === undefined ? {} : { dx }), ...(dy === undefined ? {} : { dy }) };
}

/** The lines `box` is on, and whether by its middle or by an edge. */
export function hits(box: Bounds, lines: Line[]): Hit[] {
  return lines.flatMap((line): Hit[] => {
    const [start, size] = along(box, line.axis);
    if (Math.abs(start + size / 2 - line.at) < SAME) return [{ ...line, how: "core" }];
    return Math.abs(start - line.at) < SAME || Math.abs(start + size - line.at) < SAME ? [{ ...line, how: "edge" }] : [];
  });
}

export function showHits(surface: SVGSVGElement, found: Hit[], canvas: { width: number; height: number }): void {
  clearHits(surface);
  if (!found.length) return;
  surface.append(s("g", { class: "snap-guides" }, ...found.map(({ axis, at, how }) =>
    s("line", { class: `snap-line ${how}`, attrs: axis === "x" ? { x1: at, x2: at, y1: 0, y2: canvas.height } : { x1: 0, x2: canvas.width, y1: at, y2: at } }))));
}
export function clearHits(surface: SVGSVGElement): void {
  surface.querySelector(":scope > .snap-guides")?.remove();
}
