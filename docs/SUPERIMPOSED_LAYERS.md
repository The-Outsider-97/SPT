# Native superimposed layers — first vertical slice

Paired branch: SLAI `spt-dynamic-native-layers` (native feature `superimposed-layers-v1`). App branch: `spt-dynamic-persistent-layers`. Existing SPT main includes the earlier pointer guard. No agents changed.

## Usage

In Objects & Layers, open an eligible standalone object's More actions menu. Superimpose it throughout the presentation, on selected slides (including the current source), or as click-through decoration. Use the same menu to reorder the superimposed plane or remove its policy. On other visible slides, Edit source goes to the owning slide. Existing property editing, visibility, lock and undo/redo stay authoritative.

Native documents retain one owned element and its asset reference. Up to 64 ordered references have a mode and optional explicit slide IDs. Removal prunes obsolete policy references transactionally. Runtime variables and bound text/visibility use the existing interaction dispatcher, including manual actions in direct mode. Layers render outside slide transitions. The live and offline viewers share scene helpers and retain an unchanged plane DOM.

The required native feature prevents older readers silently dropping policies. SVG/PPTX disclose static slide-local approximation. PDF/PNG draw the visible authored layer and warn about loss of runtime policy. The outline lists content at its source.

## Boundaries

First static 2D layer implementation, **not** complete dynamic presentations. Supports text, shape, image, SDRW, chart, table and diagram; not groups, connectors, placeholders, slide-local animation tracks, automatic layer actions, geometry hit testing, modal interaction, media controls, 3D, independent sub-presentations, presenter-only layers or arbitrary layer lifecycle. Copy and duplicate of a layer source are refused until demoted. Scope is all slides or explicit IDs; layer state is limited to existing show variables and bindings. Direct mode uses the whole rectangular object frame. Agent-independent.

## Qualification

Added native tests for round-trip, manifest, scope, ordering, visibility, deletion, rollback, undo/redo, navigation/action dispatch and export reporting, plus live/offline browser cases for direct interception, click-through and retained DOM identity. Full paired checkout unavailable due to GitHub DNS failure. These new suites have not been executed in the actual app; JS is manually synchronized and the manifest needs a fresh build.

```sh
cd applications/spt
npm run typecheck
npm run build
cd ../..
python -m pytest -q tests/presentation_formats/test_spt_superimposed.py
python -m applications.spt.tests.browser
python -m applications.spt.release_check
```
