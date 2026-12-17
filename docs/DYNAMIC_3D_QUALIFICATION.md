# Dynamic 3D and superimposed layers — qualification status

The native companion implementation is in SLAI PR #135 (merged into SLAI-v.2.5 during development). SPT PR #15 contains the first bounded end-to-end implementation and was merged into main during development. This follow-up adds visible-fragment click routing and an integrated GPU acceptance test. Merging code does not establish operational readiness.

## Authoring

Use a paired SLAI checkout with both `superimposed-layers-v1` and `dynamic-model-view-v1`. Insert → 3D model accepts native SGEO and strictly lossless GLB conversion. Select the inserted object and open 3D viewing options in the object inspector. The existing Objects & Layers menu promotes eligible objects across the presentation or selected slides, changes their order and removes their persistent policy.

Playback uses a presentation-session clock and independent camera offsets. Drag/arrow keys orbit; +/- zoom; Home resets; click visible geometry inspects the nearest component. Native model data and camera settings are immutable during a show. Portable web export includes the bounded geometry data and existing client modules. Static picture/PDF exports use an authored-pose rasterization; export must report a renderer failure rather than produce a blank model. PPTX/SVG native export may use a disclosed placeholder.

## Evidence

- Isolated strict TypeScript compilation of the initial renderer using shared math API declarations succeeded. The full paired app typecheck and distribution regeneration have not been run.
- 15 focused browser assertions passed using the renderer and a locally recreated subset of shared camera math: rotation loop/range, reduced-motion policy, axis matrix, camera constraints/reset, nearest ray hit and miss, retained viewport identity, explicit unavailable-WebGL error, and failed snapshot refusal.
- Six focused Chromium input assertions passed with a real SVG/2D-canvas fixture: opaque geometry stays with model, transparent pixel reaches lower link or background, cross-target drag cancels, ordinary background works, unavailable model fails closed.
- GPU pixel rendering is NOT verified: local Chromium refuses WebGL 2 even with a software-rendering request. Full repository clone was blocked by network/DNS. Native unit tests and integrated browser tests are committed but unexecuted here. The SLAI companion GitHub compliance and CI runs reported failure; logs returned 404, so the cause is unknown.

## Required acceptance

From the paired checkouts, run native presentation tests, SPT full TypeScript build and SPT browser suites on a supported WebGL 2 browser. The dynamic-live/dynamic-web tests require actual rendered pixels, visible rotation and retained viewport; no GPU skip counts as passing. Check authoring/import, roundtrip, undo/redo and autosave/recovery. Run the existing release qualification commands and benchmark CPU/GPU/memory with multiple models.

## Current limits

This is bounded surface rendering, not full parity with the complete requested specification. SGEO originals are retained. Materials are opaque base colors; textures, transparency and embedded SGEO animation are reported as not evaluated. Input supports mouse/keyboard and a single primary pointer; gesture routing, accessibility, overlapping dynamic models and presenter/audience synchronization need integrated qualification. Static 2D layers support direct or click-through policy and explicit slide scope; generic stateful media, groups, presenter-only layers, modal layers, full conditional lifecycle and nested presentations are not implemented. Remaining formats, richer rotation/pivot/easing/start-stop policies, component-linked information layers, exploded views, model parameter actions/bindings and agent-assisted proposals are outstanding. No agent modifications or agent dependencies were introduced.
