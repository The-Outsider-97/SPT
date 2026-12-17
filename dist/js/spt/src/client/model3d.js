/** SPT's bounded, shared WebGL surface viewer. SGEO owns all mesh extraction. */
import { cameraMatrices, identity, multiply, normalise, rayThrough, rayTriangle } from "../../../tools/web/src/math3d.js";
const RAD = Math.PI / 180;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
export const DEFAULT_VIEW = { enabled: true, axis: [0, 0, 1], speed: 15, range: 360, mode: "turntable", loop: "continuous", cycles: 1, projection: "perspective", yaw: 45, pitch: 30, zoom: 1 };
export function rotationAngle(v, seconds, reduced = false) {
    if (!v.enabled || reduced || !v.speed)
        return 0;
    const distance = Math.max(0, seconds) * Math.abs(v.speed), r = v.range;
    let phase = distance % r;
    if (v.loop === "once")
        phase = Math.min(r, distance);
    else if (v.loop === "finite" && distance >= r * v.cycles)
        phase = r;
    else if (v.loop === "ping_pong") {
        const q = distance % (2 * r);
        phase = q <= r ? q : 2 * r - q;
    }
    return Math.sign(v.speed) * phase;
}
export function axisMatrix(axis, degrees) {
    const [x, y, z] = normalise(axis), a = degrees * RAD, c = Math.cos(a), s = Math.sin(a), t = 1 - c;
    return Float32Array.from([t * x * x + c, t * x * y + s * z, t * x * z - s * y, 0, t * x * y - s * z, t * y * y + c, t * y * z + s * x, 0, t * x * z + s * y, t * y * z - s * x, t * z * z + c, 0, 0, 0, 0, 1]);
}
export function changeCamera(old, g, initial) {
    if (g.reset)
        return { yaw: initial.yaw, pitch: initial.pitch, zoom: initial.zoom };
    return { yaw: ((((old.yaw + (g.yaw ?? 0) + 180) % 360) + 360) % 360) - 180, pitch: clamp(old.pitch + (g.pitch ?? 0), -85, 85), zoom: clamp(old.zoom * (g.zoom ?? 1), .25, 4) };
}
function matrices(config, view, angle, w, h) {
    const yaw = (view.yaw + (config.mode === "orbit" ? angle : 0)) * RAD;
    const camera = { yaw, pitch: view.pitch * RAD, distance: Math.max(1.15, 3.8 / view.zoom) * Math.max(1, h / w), target: [0, 0, 0], ortho: config.projection === "orthographic" };
    const model = config.mode === "turntable" ? axisMatrix(config.axis, angle) : identity();
    const vp = cameraMatrices(camera, w, h, 1).viewProjection;
    return { model, mvp: multiply(vp, model) };
}
function meshData(value) {
    const m = value;
    if (!m || !Array.isArray(m.parts) || m.parts.length > 512 || !m.parts.length)
        throw Error("Invalid 3D mesh response.");
    let vertices = 0, triangles = 0;
    for (const p of m.parts) {
        if (!p || typeof p.id !== "string" || typeof p.name !== "string" || !Array.isArray(p.positions) || !Array.isArray(p.indices) || !Array.isArray(p.color) || p.color.length !== 3 || p.positions.length % 3 || p.indices.length % 3)
            throw Error("Invalid 3D component.");
        vertices += p.positions.length / 3;
        triangles += p.indices.length / 3;
        if (vertices > 100000 || triangles > 120000 || p.positions.some(n => typeof n !== "number" || !Number.isFinite(n) || Math.abs(n) > 1.00001) || p.indices.some(n => !Number.isInteger(n) || n < 0 || n >= p.positions.length / 3) || p.color.some(n => typeof n !== "number" || !Number.isFinite(n) || n < 0 || n > 1))
            throw Error("3D mesh exceeds viewing limits.");
    }
    if (!triangles)
        throw Error("No triangle surfaces in model.");
    if (new Set(m.parts.map(p => p.id)).size !== m.parts.length)
        throw Error("Duplicate component identity.");
    return m;
}
const assets = new Map();
function load(url) {
    let result = assets.get(url);
    if (result) {
        assets.delete(url);
        assets.set(url, result);
        return result;
    }
    result = fetch(url, { credentials: "same-origin" }).then(r => { if (!r.ok)
        throw Error("3D asset could not be loaded."); return r.json(); }).then(meshData);
    assets.set(url, result);
    result.catch(() => { if (assets.get(url) === result)
        assets.delete(url); });
    while (assets.size > 8)
        assets.delete(assets.keys().next().value);
    return result;
}
const VS = `#version 300 es
in vec3 position;
uniform mat4 mvp;
uniform mat4 model;
out vec3 world;
void main(){world=(model*vec4(position,1.0)).xyz;gl_Position=mvp*vec4(position,1.0);}`;
const FS = `#version 300 es
precision highp float;
in vec3 world;
uniform vec3 base;
uniform bool selected;
out vec4 color;
void main(){vec3 n=normalize(cross(dFdx(world),dFdy(world)));if(!gl_FrontFacing)n=-n;float light=.38+.62*abs(dot(n,normalize(vec3(.4,-.6,1.0))));vec3 rgb=pow(max(base*light,vec3(0.0)),vec3(1.0/2.2));if(selected)rgb=mix(rgb,vec3(1.0,.62,.12),.55);color=vec4(rgb,1.0);}`;
class Renderer {
    canvas = document.createElement("canvas");
    gl;
    program;
    pos;
    uniforms;
    buffers = new Map();
    constructor() {
        const gl = this.canvas.getContext("webgl2", { alpha: true, antialias: true, preserveDrawingBuffer: true, premultipliedAlpha: false });
        if (!gl)
            throw Error("This browser does not support WebGL 2.");
        this.gl = gl;
        const shader = (type, source) => { const s = gl.createShader(type); if (!s)
            throw Error("Shader allocation failed."); gl.shaderSource(s, source); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
            const error = gl.getShaderInfoLog(s);
            gl.deleteShader(s);
            throw Error(error || "3D shader compilation failed.");
        } return s; };
        const vs = shader(gl.VERTEX_SHADER, VS), fs = shader(gl.FRAGMENT_SHADER, FS), p = gl.createProgram();
        if (!p)
            throw Error("3D program allocation failed.");
        gl.attachShader(p, vs);
        gl.attachShader(p, fs);
        gl.linkProgram(p);
        gl.deleteShader(vs);
        gl.deleteShader(fs);
        if (!gl.getProgramParameter(p, gl.LINK_STATUS)) {
            const error = gl.getProgramInfoLog(p);
            gl.deleteProgram(p);
            throw Error(error || "3D program linking failed.");
        }
        this.program = p;
        this.pos = gl.getAttribLocation(p, "position");
        this.uniforms = Object.fromEntries(["mvp", "model", "base", "selected"].map(k => [k, gl.getUniformLocation(p, k)]));
    }
    geometry(mesh) {
        const gl = this.gl, known = this.buffers.get(mesh);
        if (known) {
            this.buffers.delete(mesh);
            this.buffers.set(mesh, known);
            return known;
        }
        const list = [];
        try {
            for (const part of mesh.parts) {
                const positions = gl.createBuffer(), indices = gl.createBuffer();
                if (!positions || !indices) {
                    if (positions)
                        gl.deleteBuffer(positions);
                    if (indices)
                        gl.deleteBuffer(indices);
                    throw Error("3D buffer allocation failed.");
                }
                list.push({ positions, indices, count: part.indices.length, part });
                gl.bindBuffer(gl.ARRAY_BUFFER, positions);
                gl.bufferData(gl.ARRAY_BUFFER, Float32Array.from(part.positions), gl.STATIC_DRAW);
                gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, indices);
                gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, Uint32Array.from(part.indices), gl.STATIC_DRAW);
            }
            if (gl.getError() !== gl.NO_ERROR)
                throw Error("3D geometry upload failed.");
        }
        catch (e) {
            for (const b of list) {
                gl.deleteBuffer(b.positions);
                gl.deleteBuffer(b.indices);
            }
            throw e;
        }
        this.buffers.set(mesh, list);
        while (this.buffers.size > 6) {
            const first = this.buffers.keys().next().value;
            for (const b of this.buffers.get(first)) {
                gl.deleteBuffer(b.positions);
                gl.deleteBuffer(b.indices);
            }
            this.buffers.delete(first);
        }
        return list;
    }
    draw(mesh, canvas, config, view, angle, selected) {
        const gl = this.gl;
        if (gl.isContextLost())
            throw Error("WebGL context was lost.");
        const w = canvas.width, h = canvas.height;
        if (this.canvas.width !== w)
            this.canvas.width = w;
        if (this.canvas.height !== h)
            this.canvas.height = h;
        const { model, mvp } = matrices(config, view, angle, w, h);
        gl.viewport(0, 0, w, h);
        gl.clearColor(0, 0, 0, 0);
        gl.clearDepth(1);
        gl.enable(gl.DEPTH_TEST);
        gl.disable(gl.BLEND);
        gl.disable(gl.CULL_FACE);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        gl.useProgram(this.program);
        gl.uniformMatrix4fv(this.uniforms.mvp, false, mvp);
        gl.uniformMatrix4fv(this.uniforms.model, false, model);
        gl.enableVertexAttribArray(this.pos);
        for (const b of this.geometry(mesh)) {
            gl.bindBuffer(gl.ARRAY_BUFFER, b.positions);
            gl.vertexAttribPointer(this.pos, 3, gl.FLOAT, false, 0, 0);
            gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, b.indices);
            gl.uniform3fv(this.uniforms.base, b.part.color);
            gl.uniform1i(this.uniforms.selected, b.part.id === selected ? 1 : 0);
            gl.drawElements(gl.TRIANGLES, b.count, gl.UNSIGNED_INT, 0);
        }
        const ctx = canvas.getContext("2d");
        if (!ctx)
            throw Error("Cannot display 3D pixels.");
        ctx.clearRect(0, 0, w, h);
        ctx.drawImage(this.canvas, 0, 0);
        return mvp;
    }
}
let renderer;
function render(mesh, canvas, v, view, angle, selected) {
    if (!renderer || renderer.gl.isContextLost())
        renderer = new Renderer();
    return renderer.draw(mesh, canvas, v, view, angle, selected);
}
/** Hit-test the actual opaque fragments of the rendered model, not its rectangular viewport.
 * Loading and failed views consume input so an unavailable asset cannot trigger an unintended slide advance. */
export function modelViewportHit(canvas, x, y) {
    if (canvas.dataset.modelReady !== "true")
        return true;
    const fo = canvas.closest("foreignObject"), matrix = fo?.getScreenCTM(), rect = canvas.getBoundingClientRect();
    try {
        const point = matrix ? new DOMPoint(x, y).matrixTransform(matrix.inverse()) : null;
        const nx = point && fo ? (point.x - fo.x.baseVal.value) / fo.width.baseVal.value : (x - rect.left) / rect.width;
        const ny = point && fo ? (point.y - fo.y.baseVal.value) / fo.height.baseVal.value : (y - rect.top) / rect.height;
        if (!Number.isFinite(nx) || !Number.isFinite(ny) || nx < 0 || nx >= 1 || ny < 0 || ny >= 1)
            return false;
        return (canvas.getContext("2d")?.getImageData(Math.floor(nx * canvas.width), Math.floor(ny * canvas.height), 1, 1).data[3] ?? 255) > 0;
    }
    catch {
        return true;
    }
}
export function pickPart(mesh, mvp, x, y) {
    const ray = rayThrough(mvp, x, y);
    if (!ray)
        return null;
    let best = Infinity, hit = null;
    for (const part of mesh.parts) {
        const p = part.positions;
        const vertex = (i) => [p[i * 3], p[i * 3 + 1], p[i * 3 + 2]];
        for (let i = 0; i < part.indices.length; i += 3) {
            const t = rayTriangle(ray, vertex(part.indices[i]), vertex(part.indices[i + 1]), vertex(part.indices[i + 2]));
            if (t !== null && t < best) {
                best = t;
                hit = part;
            }
        }
    }
    return hit;
}
const mounted = new WeakMap(), ready = new WeakMap(), active = new Set();
let frame = 0, lastFrame = 0;
function pump(now) {
    frame = 0;
    if (now - lastFrame >= 32) {
        lastFrame = now;
        for (const m of active) {
            if (m.node.isConnected) {
                m.lastSeen = now;
                m.draw();
            }
            else if (now - m.lastSeen > 1000)
                active.delete(m);
        }
    }
    if (active.size)
        frame = requestAnimationFrame(pump);
}
function wake(m) { m.lastSeen = performance.now(); active.add(m); if (!frame)
    frame = requestAnimationFrame(pump); }
export function mountModel(id, url, config, width, height, description, persistent, runtime) {
    const key = JSON.stringify([url, config, width, height, description, persistent]);
    const cache = runtime ? (mounted.get(runtime) ?? new Map()) : undefined;
    if (runtime && cache)
        mounted.set(runtime, cache);
    const old = cache?.get(id);
    if (old?.key === key) {
        wake(old);
        return old.node;
    }
    const node = document.createElement("div"), canvas = document.createElement("canvas"), status = document.createElement("span");
    node.style.cssText = "position:relative;width:100%;height:100%;overflow:hidden";
    canvas.style.cssText = "display:block;width:100%;height:100%;touch-action:none";
    const scale = Math.min(2, 640 / Math.max(1, width, height));
    canvas.width = Math.max(1, Math.round(width * scale));
    canvas.height = Math.max(1, Math.round(height * scale));
    canvas.dataset.modelViewport = id;
    canvas.setAttribute("aria-label", description || "3D model");
    canvas.setAttribute("role", "img");
    status.style.cssText = "position:absolute;left:4px;bottom:4px;right:4px;font:12px system-ui;color:#172c25;background:#fffC;pointer-events:none";
    status.setAttribute("role", "status");
    status.textContent = "Loading 3D model…";
    node.append(canvas, status);
    let mesh, mvp, selected = null, drag = null, pending = null, last = "", failed = false;
    const current = () => runtime?.view(id) ?? { yaw: config.yaw, pitch: config.pitch, zoom: config.zoom };
    const draw = () => {
        if (!mesh || failed || runtime && !runtime.active())
            return;
        const base = current(), view = changeCamera(base, drag?.gesture ?? pending ?? {}, config);
        const angle = rotationAngle(config, runtime?.time(id, persistent) ?? 0, runtime?.reduced() ?? true);
        const signature = JSON.stringify([view, angle, selected]);
        if (signature === last)
            return;
        try {
            mvp = render(mesh, canvas, config, view, angle, selected);
            last = signature;
        }
        catch (e) {
            failed = true;
            status.textContent = e instanceof Error ? e.message : String(e);
        }
    };
    const loaded = load(url).then(data => { mesh = data; draw(); if (failed)
        throw Error(status.textContent || "3D rendering failed."); status.textContent = data.warnings?.join(" ") || ""; canvas.dataset.modelReady = "true"; }).catch(e => { failed = true; status.textContent = e instanceof Error ? e.message : String(e); throw e; });
    // Ordinary viewing displays errors locally; explicit export waits for success.
    void loaded.catch(() => { });
    ready.set(canvas, loaded);
    const item = { node, canvas, key, draw, lastSeen: performance.now(), ready: loaded };
    if (runtime && cache) {
        cache.set(id, item);
        while (cache.size > 64)
            cache.delete(cache.keys().next().value);
        wake(item);
        canvas.tabIndex = 0;
        canvas.setAttribute("aria-description", "Drag or use arrow keys to orbit; plus and minus zoom; Home resets; click to inspect a component.");
        canvas.style.cursor = "grab";
        const commit = (g) => { if (pending)
            return; pending = g; draw(); void Promise.resolve().then(() => runtime.change(id, g)).catch(e => { status.textContent = e instanceof Error ? e.message : String(e); }).finally(() => { pending = null; last = ""; draw(); }); };
        canvas.addEventListener("pointerdown", e => { if (e.button !== 0 || !e.isPrimary || pending)
            return; e.stopPropagation(); canvas.setPointerCapture(e.pointerId); drag = { pointer: e.pointerId, x: e.clientX, y: e.clientY, gesture: {} }; canvas.style.cursor = "grabbing"; });
        canvas.addEventListener("pointermove", e => { if (drag?.pointer !== e.pointerId)
            return; drag.gesture = { yaw: clamp((e.clientX - drag.x) * .5, -360, 360), pitch: clamp((e.clientY - drag.y) * .5, -180, 180) }; draw(); });
        const finish = (e, cancel) => { if (drag?.pointer !== e.pointerId)
            return; const d = drag; drag = null; canvas.style.cursor = "grab"; if (cancel) {
            last = "";
            draw();
            return;
        } e.stopPropagation(); if (Math.hypot(e.clientX - d.x, e.clientY - d.y) > 4) {
            commit(d.gesture);
            return;
        } if (mesh && mvp) {
            const fo = canvas.closest("foreignObject");
            const ctm = fo?.getScreenCTM();
            const r = canvas.getBoundingClientRect();
            const p = ctm ? new DOMPoint(e.clientX, e.clientY).matrixTransform(ctm.inverse()) : null;
            const nx = p ? (p.x - (fo?.x.baseVal.value ?? 0)) / width : (e.clientX - r.left) / r.width;
            const ny = p ? (p.y - (fo?.y.baseVal.value ?? 0)) / height : (e.clientY - r.top) / r.height;
            const hit = pickPart(mesh, mvp, nx * 2 - 1, 1 - ny * 2);
            selected = hit?.id ?? null;
            status.textContent = hit ? "Selected: " + hit.name : (mesh.warnings?.join(" ") || "");
            draw();
        } };
        canvas.addEventListener("pointerup", e => finish(e, false));
        canvas.addEventListener("pointercancel", e => finish(e, true));
        canvas.addEventListener("lostpointercapture", e => finish(e, true));
        canvas.addEventListener("click", e => { e.preventDefault(); e.stopPropagation(); });
        canvas.addEventListener("wheel", e => { if (!modelViewportHit(canvas, e.clientX, e.clientY))
            return; e.preventDefault(); e.stopPropagation(); commit({ zoom: e.deltaY < 0 ? 1.12 : 1 / 1.12 }); }, { passive: false });
        canvas.addEventListener("keydown", e => { const gestures = { ArrowLeft: { yaw: -10 }, ArrowRight: { yaw: 10 }, ArrowUp: { pitch: 10 }, ArrowDown: { pitch: -10 }, "+": { zoom: 1.12 }, "=": { zoom: 1.12 }, "-": { zoom: 1 / 1.12 }, Home: { reset: true } }; const g = gestures[e.key]; if (!g)
            return; e.preventDefault(); e.stopPropagation(); commit(g); });
    }
    return node;
}
/** Rasterize the authored 3D pose before existing SVG-to-picture export. */
export async function snapshotModelViews(root) {
    for (const canvas of root.querySelectorAll("canvas[data-model-viewport]")) {
        const task = ready.get(canvas);
        if (!task)
            throw Error("3D model renderer is not ready.");
        await task;
        const image = document.createElement("img");
        image.alt = canvas.getAttribute("aria-label") || "3D model";
        image.src = canvas.toDataURL("image/png");
        image.style.cssText = "display:block;width:100%;height:100%";
        await image.decode();
        canvas.replaceWith(image);
    }
}
