# Dynamic presentation environment — architectural qualification, first increment

Status: **P0 partial only**. This branch does not implement a 3D renderer, automatic 3D rotation, persistent presentation layers, or a new native feature. Do not treat it as completion of the dynamic presentation specification.

## Inspected baseline

- SPT main: `5ddc4b7855020e4ff1a51836e46bf88f81f6c8d2cbd21b482456d5e137777b12` (merge #13, 17 December 2026).
- Paired SLAI-v.2.5: `a54b4516f5b4cad133f16bc5285344cd59456e23` (merge #134, 17 December 2026). The default SLAI main was older (`c0205ede00679b7b19180d26098ee0f8b27a8b7e`).
- SPT app/api composition, README, declarative contracts, scene, live and standalone players, visual import routes and upload UI; paired native document, elements, embeds, layers, display-list compiler and SGEO facade.

## Findings and reuse decisions

| Existing responsibility | Implication |
| --- | --- |
| Native `SPTDocument.add_native_embed` and `spt_embeds.validate_native_bytes` already accept SGEO and content-address assets. | Keep SGEO authoritative; no second geometry format or asset archive. |
| SGEO document facade already has scene hierarchies, native animation, materials, component IDs, parameters and meshing. | Use these contracts, not a second CAD or animation model. Qualify actual render conversion and picking before exposing imports. |
| SPT `scene.ts` renders SVG commands; SGEO embeds still use the existing unsupported-content placeholder. | 3D requires genuine depth-aware rendering; changing a placeholder or declaring a new kind is not implementation. |
| Native `spt_rendering.compile_slide` compiles the current slide, and `spt_layers.py` handles slide-local ordering/group membership. | Persistent composition needs a native ownership/lifecycle contract, not duplicate slide objects or additional stacking controls. |
| Live `show.ts` and portable `player.ts` replace frames, and share `scene.ts`. Native playback controls own the session sequence. | Shared input ownership is a prerequisite; never bypass native session control or create a second player. |
| Declarative runtime has bounded automatic events, typed variables and atomic action dispatch. It does not expose generic sliders or arbitrary model mutation. | Extend existing validated dispatch and bindings only when model and layer capabilities are qualified. |
| Live presentation is served by a paired native SLAI facade; standalone HTML bundles a fixed set of client modules. | Changes need native/headless, editor, live/audience, static and standalone export qualification; no SPT-specific agents. |

## Implemented

A shared `guardShowPointer` in the existing scene module is installed in both show viewers. It records primary pointer ownership at press, tracks movement, cancellation and release, and consumes ambiguous clicks in capture phase before either object activation or the underlying next-slide handler. A drag threshold of 8 CSS pixels is a provisional conservative default; ordinary clicks, keyboard activation, presenter controls outside the stage and subsequent gestures remain available. A frame replacement that produces no valid click is not forcibly replayed. This is a guard for current declarative objects, not a geometry hit tester or overlay gesture manager.

The automatic-event browser scenario now exercises control-to-background and background-to-control drags and a normal background click in both viewers. The application/API subprocess test previously asserted 160 routes while its sibling asserted 166; it now verifies the child process has the same route count as the parent without duplicating that literal.

## Evidence and limits

- Isolated strict TypeScript compilation of the exact new helper: passed with TypeScript 5.8.3, target/module ES2022 and DOM/ES2023 libraries.
- Actual headless Chromium (local browser with Python Playwright): reproduced the unguarded control-to-background drag advancing the stage. With guard enabled: 11 assertions passed for replacement safety, direct action, background advancement, cross-target drags in both directions, different-object drag, return-to-origin drag, keyboard activation, release outside stage, subsequent navigation and disposal. Frame replacement alone produced no click in that browser even without the guard; no claim that that particular failure was reproduced.
- The focused Chromium fixture used the actual helper with an SVG stage and normal DOM event propagation, not a full SPT instance. Mouse only; touch, multi-pointer, actual persistent layer ownership and hardware performance are unqualified.
- Local Git clone failed because github.com could not be resolved. Repository sources were inspected through the GitHub connector. Distributed JS was synchronized with the isolated TypeScript compilation and matching call sites, not a full paired build; the distribution manifest is not regenerated.
- Full application, native regression tests, added integrated browser cases, export, profiling, recovery, accessibility and release checks **not run**. No SLAI source or agents changed.

## Next implementation gates

1. Obtain a paired checkout; establish green baseline or document existing failures. Run `npm run typecheck`, `npm run build`, `python -m applications.spt.tests.browser` and `python -m applications.spt.release_check` from their documented locations.
2. Qualify a bounded SGEO scene-to-render bridge using existing validated native meshing and immutable asset IDs. Prove rendering, depth/picking, resource lifetime and static/offline export policies before adding controls. Avoid scene reallocation on every frame.
3. Extend the native format and transaction compiler only as required for 3D view/rotation behaviour and persistent layers; use required-feature negotiation, ownership/reference validation and a monotonic session clock. Define exact transform composition, capture, visibility, navigation, pause and restart semantics before UI.
4. Compose persistent content outside transient slide transitions, with validated input arbitration and independent lifecycle. Verify audience/presenter state and export warnings. Extend the existing Objects & Layers panel rather than creating a second browser.
5. Qualify combined content, data bindings, accessibility and agent proposals after deterministic core functionality is proven. Implement the mandatory end-to-end demonstration and profile actual CPU/GPU/memory on supported hardware.
