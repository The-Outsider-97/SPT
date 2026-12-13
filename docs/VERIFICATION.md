# Implementation and verification

12 December 2026 · [Authoring guide](AUTHORING.md) · [Example presentation](../examples/authoring-motion.spt) · [Companion SLAI pull request](https://github.com/The-Outsider-97/SLAI/pull/127)

## Object, glyph and slide morphs · 13 December 2026

[Open the example](../examples/morph-studio.spt) · [Try the workflows](AUTHORING.md#morphing-objects-and-text) · [Companion SLAI #128](https://github.com/The-Outsider-97/SLAI/pull/128) · [Native format, algorithms and references](https://github.com/The-Outsider-97/SLAI/blob/17872162a2a8999455e47c1998c446e524432e38/src/utils/presentation_formats/README.md#object-morphs-and-slide-routes)

### Architecture and scope

The initial editor on [SPT main](https://github.com/The-Outsider-97/SPT/commit/0b02b0f03e226b93247c524daeb015390ea4003460f840ba437937a2c87c815f) could change geometry inside one object if every key had matching IDs, controls and topology. Its slide effects composited full slides. This update preserves those tools and the [assistant work](https://github.com/The-Outsider-97/SPT/commit/f204b7013345ca68bc3dddf63f5a909170f27a1d852eaa5ddd2717990de1b4a5). [SLAI #127](https://github.com/The-Outsider-97/SLAI/pull/127) merged during development. The maintained [SLAI-v.2.5 release at 0d822d5](https://github.com/The-Outsider-97/SLAI/commit/0d822d5690275e539ef317688807219462cc25bc) and the original tested companion head 30066b0 had zero file differences.

The native scene compiler now resolves ordinary tracks, document geometry and world transforms before evaluating object pairs. Both animation and navigation call the same evaluator. The editor sends versioned trial requests, then commits through the ordinary animation or transition operation. The timeline shows the new track and its endpoint diamonds. The presenter and audience render the compiled scene through the existing SVG renderer. The export path samples that same scene for supported routes, including hidden links. Native packages contain only the authored instructions. An object remains selectable, editable and available to the assistant after serving as a morph endpoint.

### Results and reproduction

Windows, Python 3.12.10, fontTools 4.56, Node Playwright and local Chrome. Follow [the paired checkout instructions](AUTHORING.md#run-the-paired-application). The expanded checkout also contained Writer and extra regression tests. Counts from different runs overlap.

```powershell
Push-Location applications/spt
npm.cmd run typecheck
npm.cmd run build
Pop-Location
tsc.cmd -p applications/tools/tsconfig.json
python -X utf8 -c "from applications.tools.startup import client_changes; from pathlib import Path; s=Path('applications/spt');print(client_changes(s,s/'dist'))"
python -X utf8 -m pytest -p no:cacheprovider -q tests/presentation_formats/test_spt_morph.py applications/spt/tests/test_morph.py --tb=short
python -X utf8 -m pytest -p no:cacheprovider -q applications/tools/tests/test_server.py::AuthTests::test_rejected_post_does_not_leave_its_body_on_the_next_request --tb=short
python -X utf8 -m pytest -p no:cacheprovider -q tests/presentation_formats/test_spt_studio.py::test_http_open_replacement_stale_guard_and_failed_upload_preserve_deck --tb=short
python -X utf8 -m pytest -p no:cacheprovider -q tests/presentation_formats applications/tools/tests applications/spt/tests -rs
python -X utf8 -m applications.spt.tests.browser
python -X utf8 -m applications.spt.tests.browser --agents
python -X utf8 -m applications.spt.tests.benchmark_morph
python -X utf8 -m pytest -p no:cacheprovider -q
```

| Scope | Observed outcome |
| --- | --- |
| Focused morph cases | 43 passed. Covered arc alignment, contour area, Bézier handles, open and closed paths, holes, triangles, stars, glyphs and combining marks, missing fonts, SDRW, lifecycle, parallel pairs, seeking, hidden branches, interrupted Back, reduced motion, clipboard, deletion, recovery, corrupt inputs, stale edits, export and reopen. |
| Paired repositories | 253 passed, 14 skipped. Eleven require POSIX and three require Python Playwright. |
| Expanded checkout | 355 passed, 17 skipped. Eleven require POSIX, four Python Playwright and two python-pptx. Both suites warned about the deliberately duplicated archive member in the package rejection test. |
| Transport regression | Two earlier expanded runs had 353 passes and one failure. Windows aborted a reused HTTP connection after an unauthorized POST left its body unread. The original isolated case failed too. A new regression failed before the handler fix. Both isolated tests passed afterward. The handler closes the unconsumed request stream and retains reusable connections on a successful read. |
| Editor and generated files | SPT and shared TypeScript checks passed. The build completed and startup reported an empty change list. npm warned about an existing http-proxy setting. |
| Browser | Chrome verified selected IDs, sampled path bounds, undo/redo, text targets, explicit slide links, matching presenter and audience paths, offline forward and reverse playback, reduced motion and earlier workflows. The live agent run verified scoped privacy review, English correction, provenance, selective Reader import and undo. A dependency warned about deprecated pynvml. |
| Repository-wide run | Collection stopped at tests/test_splanner.py and tests/test_vqc_trainer.py. The imports applications.splanner.app and train_vqc were missing. Pytest also warned about the TestGenerator initializer. |
| Remote checks | The three SLAI Actions workflows reported failure with no recorded job steps at review time. The passing results above are local. |

### Timing

The example benchmark records one first call and 357 warm evaluations per scene. Durations include the Python scene compiler. Browser paint, network transport and exports are separate.

| Native scene | First call | Warm median | Warm p95 |
| --- | ---: | ---: | ---: |
| Rounded block into circle | 37.53 ms | 0.83 ms | 1.11 ms |
| O into circle | 746.10 ms | 0.87 ms | 1.22 ms |
| Three simultaneous cross-slide pairs | 17.83 ms | 1.73 ms | 2.12 ms |

The offline Chrome test at 1540 × 1000 counted 59.9 SVG updates per second over the two-second, three-pair route. The player skips repeated samples. This measures DOM updates on this machine. It provides no guarantee of screen refresh rate, live polling speed or performance on another deck. Cold font discovery and extraction can delay the first text morph. The exported player caps morph routes at 360 intervals, and uses an overall limit of 120,000 command samples and 32 MiB for serialized animation parts.

### Limits

- Outline and intersection tests are sampled. A geometric match can fail for deeply concave glyphs, conflicting anchors, degenerate outlines or unsupported drawings. The preview labels hybrid rendering and crossfades. The mechanism handles independent one-to-one pairs and chains. It does not infer a split of one object into several unrelated objects.
- Native text endpoints retain the application layout. Temporary outlines use a bounded layout implementation. Browser line breaking, per-run colors, decoration, automatic fitting, complex scripts and installed font variants can differ. The local run used fontTools with simple shaping. uharfbuzz was unavailable. The complex shaping path needs separate verification.
- Full-slide preview and exported branching use settled cue states for outgoing objects. Skipping ahead can settle the previous segment. Auto-matching is heuristic and ambiguous suggestions require confirmation. Reordering objects with identical names and content can still require manual links.
- Static exports preserve authored objects. PPTX output was checked structurally for reported omissions and the Fade element. Desktop PowerPoint playback and lossless conversion were not verified.

### File inventory for this update

No files were removed. Generated assets are listed separately by their dist paths.

#### SPT

**Added**

- `dist/js/spt/src/client/morph.js`
- `examples/morph-studio.spt`
- `src/client/morph.ts`
- `tests/benchmark_morph.py`
- `tests/test_morph.py`

**Modified**

- `README.md`
- `dist/build.json`
- `dist/index.html`
- `dist/js/spt/src/client/main.js`
- `dist/js/spt/src/client/motion.js`
- `dist/js/spt/src/client/player.js`
- `dist/js/spt/src/client/scene.js`
- `dist/js/spt/src/client/timeline.js`
- `dist/js/spt/src/client/transitions.js`
- `dist/js/spt/src/client/vertices.js`
- `dist/styles.css`
- `docs/AUTHORING.md`
- `docs/VERIFICATION.md`
- `server.py`
- `share.py`
- `src/client/index.html`
- `src/client/main.ts`
- `src/client/motion.ts`
- `src/client/player.ts`
- `src/client/scene.ts`
- `src/client/styles.css`
- `src/client/timeline.ts`
- `src/client/transitions.ts`
- `src/client/types.ts`
- `src/client/vertices.ts`
- `tests/browser.cjs`
- `tests/browser.py`

#### SLAI

**Added**

- `src/utils/presentation_formats/spt_glyphs.py`
- `src/utils/presentation_formats/spt_morph.py`
- `src/utils/presentation_formats/spt_morph_geometry.py`
- `src/utils/presentation_formats/spt_morph_routes.py`
- `src/utils/presentation_formats/spt_morph_spec.py`
- `tests/presentation_formats/test_spt_morph.py`

**Modified**

- `applications/tools/server/http.py`
- `applications/tools/tests/test_server.py`
- `requirements.txt`
- `src/utils/presentation_formats/README.md`
- `src/utils/presentation_formats/schemas/spt_1_0.json`
- `src/utils/presentation_formats/spt_animations.py`
- `src/utils/presentation_formats/spt_clipboard.py`
- `src/utils/presentation_formats/spt_container.py`
- `src/utils/presentation_formats/spt_document.py`
- `src/utils/presentation_formats/spt_elements.py`
- `src/utils/presentation_formats/spt_interchange.py`
- `src/utils/presentation_formats/spt_interpolation.py`
- `src/utils/presentation_formats/spt_operations.py`
- `src/utils/presentation_formats/spt_playback.py`
- `src/utils/presentation_formats/spt_pptx.py`
- `src/utils/presentation_formats/spt_rendering.py`
- `src/utils/presentation_formats/spt_timeline.py`
- `src/utils/presentation_formats/spt_transitions.py`
- `src/utils/presentation_formats/spt_validation.py`

## Assistant follow-up · 13 December 2026

The follow-up builds on [SPT main at 0b02b0f](https://github.com/The-Outsider-97/SPT/commit/0b02b0f03e226b93247c524daeb015390ea4003460f840ba437937a2c87c815f) after the [original authoring PR](https://github.com/The-Outsider-97/SPT/pull/1) merged. Its tree matched the previously tested SPT head `14afc57`. The maintained SLAI baseline remains `a6b31a6` with [the required companion at 30066b0](https://github.com/The-Outsider-97/SLAI/commit/30066b0aeba0e07c914e640b271a2b1989e0ba6b).

### Findings and changes

- **Privacy coverage.** A synthetic email in the final block of a 503-block request was missed by the original integration. It reported all 503 scanned. With the same SLAI Privacy Agent, the revised code found that email in the last batch. It totals the agent's scanned-node counts, flags limits, validates returned locations and removes previews. An agent can still miss sensitive information.
- **Accepted edits.** Bounded proposals belong to one open deck and revision. The editor checks the version after agent calls and when applying. Multi-field fixes coalesce into one native operation per changed object or slide. Locked objects, overlaps, invented replacements, duplicate picks and stale proposals are refused. Tests cover reopening identical bytes, editing during a slow request, late responses, Unicode selection offsets, metadata and undo.
- **Document import.** Reader previews show partial extraction, selected slide counts and full speaker notes. The native text renderer auto-fits imported headings and bodies. An empty slide containing notes survives import. The actual live import test used Markdown.
- **Language and provenance.** English can run directly through SLAI when Writer is absent. With Writer present, the same integration also uses Writer's checking layer and default dictionary directory. Dutch rules corrected extra spacing. The companion Dutch word list contained only a line break. A temporary dictionary fixture verified discovery and a sample replacement. This does not measure Dutch spelling accuracy. The audit view shows revisions and providers, withholds records on failed verification and distinguishes a failed provenance mirror from a failed ledger write.

### Reproduce the follow-up

Use the paired checkout in [the guide](AUTHORING.md). The optional live browser test invokes real agents with synthetic content. Use a test checkout because the Provenance Agent can write an audit mirror to the SLAI store.

```powershell
Push-Location applications/spt
npm.cmd run typecheck
npm.cmd run build
Pop-Location
tsc.cmd -p applications/tools/tsconfig.json
python -m applications.spt --check
python -X utf8 -m pytest -p no:cacheprovider -q tests/presentation_formats applications/tools/tests applications/spt/tests -rs
python -X utf8 -m applications.spt.tests.browser
python -X utf8 -m applications.spt.tests.browser --agents
python -X utf8 -m pytest -p no:cacheprovider -q
```

| Scope | Results |
| --- | --- |
| Paired repositories | 209 passed and 14 skipped. Eleven desktop tests require POSIX and three browser tests require Python Playwright. |
| Expanded local suite with the optional Writer implementation and additional presentation regressions | 310 passed and 17 skipped. Eleven require POSIX, four Python Playwright and two python-pptx. One intermediate run had 309 passes and a Windows socket abort in the shared oversize upload test. The test passed in isolation and the full targeted rerun passed unchanged. |
| TypeScript and launch | SPT and shared TypeScript checks passed. The generated client matched the source manifest. All six registered components loaded in the Writer-equipped checkout. A redirected Windows console needed escaping for Unicode log markers. npm warned about an existing proxy configuration. |
| Chrome via Node Playwright | Passed slide checks, navigation, delayed responses, authoring, motion, file drops, recovery, presenter and audience views, and offline HTML. The live agent workflow passed both with and without Writer. It reviewed a selection and the whole deck, opened the flagged speaker notes, applied a correction, verified the ledger and imported only a selected slide. Agent loading emitted a dependency warning about deprecated pynvml. |
| Full SLAI collection | Two errors remain in `tests/test_splanner.py` and `tests/test_vqc_trainer.py` because `applications.splanner.app` and `train_vqc` are unavailable. Pytest also warned that the existing TestGenerator class has an initializer. The full suite did not run. |

The focused runs overlap. Both emitted the expected duplicate archive member warning from the package rejection test. The 21 new review test cases are included in those totals. Results are local.

## Baseline and integration

SPT `main` at [c1db651](https://github.com/The-Outsider-97/SPT/commit/c1db651b06e5f2c8f69c37deabaeb8226b6b568b486d0ac5bcfb4c28a8dc1a23) already had object editing, picture cropping, grouped operations, effects, motion paths, shared presenter and audience state, and an HTML player. The server held a deck in memory until a manual download. Text editing was limited to standalone text. The existing editor imported newer presentation and shared-client modules absent from SLAI's maintained branch.

The companion work starts at [a6b31a6 on SLAI-v.2.5](https://github.com/The-Outsider-97/SLAI/commit/a6b31a613e05f4c37c5ee5253101f3f0a5d651db). The matching local implementations of the required format and shared client modules supplied the integration baseline. The changes preserve the public `src.utils.spt` facade. The separate SPT checkout supplies the new editor in `applications/spt`. SLAI keeps its original editor folder. The [format specification](https://github.com/The-Outsider-97/SLAI/blob/30066b0aeba0e07c914e640b271a2b1989e0ba6b/src/utils/presentation_formats/README.md) includes the schema, interpolation rules and example API calls.

## Responsibilities and guarantees

| Area | Implementation |
| --- | --- |
| Shape labels | The stage places a temporary editor inside the selected shape's transform. Commit uses the existing text operation on native paragraphs and runs. The shared scene renderer handles text fit, clipping, wrapping, alignment and animated typography. |
| Drop and reuse | The client transforms drag coordinates into slide space. The server validates source bytes, creates thumbnails and deduplicates by SHA-256. A batch publishes the files and referencing objects in one undoable operation. Each deck contains its own media. Removing an unused library record cannot remove a deck asset. |
| Drawing fidelity | The SDRW reader validates the original archive. Its exporter produces vector geometry with slide-axis conversion and an inset for stroke widths. Eligible single-component drawings expose a normalized outline for editing. The source remains intact. |
| Save and recovery | The local server journals committed revisions in SQLite and stores preferences separately. A single writer captures a snapshot under the editor lock and serializes and checks it outside that lock. The server checks session and revision on re-entry. Authorized file replacement uses a same-directory temporary file, synchronization, a last digest check and atomic replacement. |
| Animation | Timeline authoring writes native tracks. Preview, live playback and HTML sampling call the same scene compiler. The offline player applies timestamped command updates. Absolute, with-previous, after-previous and click-based timing remain in one scheduler. |
| Compatibility | The existing 1.0 package gains required feature flags for shape text, verified visual media, vertex geometry, advanced paths and keyframe styles. The reader checks the declaration against the content. The legacy fixture round-tripped in the tested environment. |
| Build | The shared build copies both HTML entry points, includes shared shell sources in the SPT build record and normalizes line endings for hash comparisons. The generated client was rebuilt and the startup drift check returned an empty list. |

### Resource and trust boundaries

- Uploads accepts up to 32 files per drop, 32 MiB per file, 4 MiB for static SVG, and 128 MiB of distinct source bytes per insertion. The local catalog is limited to 5,000 items and 2 GiB of source bytes. Thumbnails load lazily in pages of 48.
- Raster imports decode each frame and limit dimensions, decoded pixels and frame count. SVG is restricted to inert vector elements and attributes. Scripts, external references, stylesheets and entity declarations are rejected. SDRW is decoded by SLAI's native format subsystem. Previews never execute imported scripts.
- Recovery keeps up to ten sessions, each with a manual version and the configured automatic history. The SQLite database is local and unencrypted. Each checkpoint stores the entire portable presentation, so large decks can consume significant disk space. [SQLite's atomic commit design](https://www.sqlite.org/atomiccommit.html) describes journal recovery.
- In-place saving requires an explicit filename and `--autosave-file`. New, opened-through-browser and recovered decks use a separate recovery copy. The external-file digest check detects a change before replacement. It cannot provide an operating-system-wide lock against unrelated writers racing the final replacement. A process failure before the first completed checkpoint can lose recent work.
- Paths accept up to 50 points after the start. Geometry has at most 64 vertices and 128 outline keys per track. Matching IDs and handle topology are required. Chord subdivision and intermediate samples bound crossing checks. They cannot prove that every mathematically possible curve intersection is absent.
- Editor preview requests at most 1,800 frames and reduces sampling density for crowded slides. HTML samples at 30 Hz by default with a cap of 1,800 samples per segment and an overall frame budget. A large export can be rejected. Reduced motion resolves triggered final values. Playback speed and smoothness still depend on the machine, browser and local server.

## Test evidence

Windows, Python 3.12.10, Pillow 11.1.0, jsonschema 4.23.0, Node 24.19.0, TypeScript 5.9.3, Node Playwright 1.64.1 and headless Chrome 158. The runs below overlap. Do not add their totals.

| Scope | Observed result |
| --- | --- |
| Initial local presentation regression suite | 132 passed, 6 skipped, 1 failed. The proofreading integration needed the optional SLAI Writer modules. With the actual modules available the baseline passed 133 with 6 skips. |
| Companion with the earlier editor from SLAI | 84 passed, 3 skipped. |
| Paired repositories with their committed presentation, app and shared-tool suites | 188 passed, 14 skipped. Three Python browser tests lacked Python Playwright and eleven desktop tests require POSIX. |
| Expanded local suite, including the additional presentation regressions and Writer proofing integration | 289 passed, 17 skipped. Four Python browser tests lacked Python Playwright, two required python-pptx, eleven required POSIX. The duplicate-ZIP-member rejection test emitted one expected warning. These additional local suites and Writer files are outside this change. |
| Dedicated SDRW curves, DXF/SVG annotations and migration | 75 passed. |
| Earlier broader run with all spatial-format tests | 957 passed, 25 skipped, 16 failed. Eleven failures involved missing Trimesh and five missing Shapely. The existing Python 3.13 environment could not launch here. Package downloads were unavailable. |
| Full SLAI collection | Interrupted by two import errors in `tests/test_splanner.py` and `tests/test_vqc_trainer.py`. The missing modules were `applications.splanner.app` and `train_vqc`. No changes were made to those subsystems. |
| SPT and shared TypeScript checks, build and launch | Passed. The command-line launcher opened the example and returned HTTP 200 for the editor and authenticated deck request. |
| Node Playwright with Chrome | Passed authoring, motion, drop, restart, live two-window playback and standalone HTML workflows. |
| SLAI GitHub Actions | Three workflows reported failure on companion commit `30066b0`. The 17 jobs exposed no executed steps. Sampled job logs were unavailable. The local results do not establish a passing remote build. |

The browser check exercises Unicode entry, commit and cancellation, zoomed single and multi-file drops, an invalid image, undo, search and list view, deduplication, download, later-session reuse, and recovery after restarting the server. It edits rotation, color and vertices, scrubs the midpoint, moves, duplicates and deletes keys, and drags a cubic path handle. It compares presenter and audience output at the final state, checks speaker notes stay private, blanks the audience display and plays the exported HTML offline. File drops use a browser DataTransfer populated with real file bytes. A separate process exits during an uncommitted database write in the recovery test.

The example contains nine simultaneous tracks, editable shape text, embedded SVG and native SDRW and a separate smooth path. Its compressed source file has SHA-256 `cf52e499240a6a721a4ccbceadc2f7126a3701134969df0842e319ad8a6e9f54`. The binary retrieved from GitHub matched the tested copy.

### Reproduce

Run from the paired SLAI root with the testing dependencies installed. The browser test requires Chrome and a resolvable Node `playwright` package. Set `SPT_BROWSER` to an installed Playwright channel if needed.

```powershell
Push-Location applications/spt
npm.cmd run typecheck
npm.cmd run build
Pop-Location
tsc -p applications/tools/tsconfig.json
python -m pytest -q tests/presentation_formats applications/tools/tests applications/spt/tests -rs
python -m pytest -q tests/spatial_formats/test_sdrw_curves.py tests/spatial_formats/test_sdrw_dxf_svg_annotations.py tests/spatial_formats/test_sdrw_v02_model_migration.py
python -m applications.spt.tests.browser
python -m applications.spt.tests.benchmark
```

### Measurements

The identical motion workload used 60 shapes, 180 tracks, six legs per shape and 180 timestamps over three seconds. Each trial timed only native scene compilation. The baseline used the matching pre-change local format modules required by SPT. A fresh copy of the older SLAI branch alone could not run this workload.

| Workload | Observed result |
| --- | --- |
| Initial compiler, ms per scene | 1.820, 1.818, 1.782. Median 1.818. |
| Updated compiler, ms per scene | 1.584, 1.600, 1.562. Median 1.584. |
| Nine-property example, ms per scene | 0.588, 0.591, 0.577. Median 0.588. |
| Register 500 distinct small SVG assets locally | 2.148 seconds total. |
| Read 500 catalog records | Median 2.697 ms over ten listings. |
| Single-object editor preview in Chrome at 1540 × 1000 | 121 observed transform changes over 2.005 seconds, including the first state. |

The browser sample counts changed transforms at animation callbacks. It does not measure physical display refresh or guarantee 60 FPS for complex scenes, live presentations or exported HTML. Compiler timing excludes network transfer, layout and painting. Absolute times vary with machine load.

## Export and verification limits

- Native SPT retains editable content. Static SVG approximates text layout. PowerPoint receives text, supported shapes and custom outlines, plus SVG for drawings in compatible viewers. WebP and BMP use a PNG representation. Native animation, audio and SDRW editing do not transfer to PowerPoint.
- PowerPoint checks inspected ZIP members, relationships, XML, text and custom geometry. Desktop PowerPoint was not used. PDF and picture exports use the browser's static drawing path. No new visual comparison was performed in Acrobat or PowerPoint.
- Rendering was exercised in Chrome on Windows. Device font availability affects metrics and continuous weight support. The tests do not establish visual equivalence across all browsers and platforms.
- The asset catalog and recovery journal are local to the selected data directory. No cross-device synchronization is provided.

## Changed files

This list covers the initial authoring changes and the Assistant follow-up. Paths are relative to each repository. The generated `dist` files are included so the application can run without a TypeScript toolchain. No files were removed.

### SPT

**Added**

- `dist/js/spt/src/client/recovery.js`
- `dist/js/spt/src/client/review.js`
- `dist/js/spt/src/client/timeline.js`
- `dist/js/spt/src/client/uploads.js`
- `dist/js/spt/src/client/vertices.js`
- `docs/AUTHORING.md`
- `docs/VERIFICATION.md`
- `examples/authoring-motion.spt`
- `examples/courtyard.svg`
- `examples/pavilion.sdrw`
- `review.py`
- `src/client/recovery.ts`
- `src/client/review.ts`
- `src/client/timeline.ts`
- `src/client/uploads.ts`
- `src/client/vertices.ts`
- `tests/benchmark.py`
- `tests/browser.cjs`
- `tests/browser.py`
- `tests/test_review.py`
- `tests/test_workspace.py`
- `workspace.py`

**Modified**

- `README.md`
- `__main__.py`
- `assistant.py`
- `dist/build.json`
- `dist/index.html`
- `dist/js/spt/src/client/assistant.js`
- `dist/js/spt/src/client/main.js`
- `dist/js/spt/src/client/motion.js`
- `dist/js/spt/src/client/path.js`
- `dist/js/spt/src/client/player.js`
- `dist/js/spt/src/client/scene.js`
- `dist/js/spt/src/client/share.js`
- `dist/js/spt/src/client/show.js`
- `dist/js/spt/src/client/stage.js`
- `dist/styles.css`
- `outline.py`
- `server.py`
- `share.py`
- `src/client/assistant.ts`
- `src/client/index.html`
- `src/client/main.ts`
- `src/client/motion.ts`
- `src/client/path.ts`
- `src/client/player.ts`
- `src/client/scene.ts`
- `src/client/share.ts`
- `src/client/show.ts`
- `src/client/stage.ts`
- `src/client/styles.css`
- `src/client/types.ts`

### SLAI

**Added**

- `applications/tools/web/shell.css`
- `applications/tools/web/shell/shell.ts`
- `src/utils/presentation_formats/spt_clipboard.py`
- `src/utils/presentation_formats/spt_effects.py`
- `src/utils/presentation_formats/spt_groups.py`
- `src/utils/presentation_formats/spt_interpolation.py`
- `src/utils/presentation_formats/spt_margins.py`
- `src/utils/presentation_formats/spt_motion.py`
- `src/utils/presentation_formats/spt_paths.py`
- `src/utils/presentation_formats/spt_pptx.py`
- `src/utils/presentation_formats/spt_sound.py`
- `src/utils/presentation_formats/spt_turn.py`
- `src/utils/presentation_formats/spt_visual.py`
- `tests/presentation_formats/test_spt_advanced.py`

**Modified**

- `applications/tools/build/build-static.mjs`
- `applications/tools/build/record-build.mjs`
- `applications/tools/startup.py`
- `applications/tools/tsconfig.json`
- `applications/tools/web/src/api.ts`
- `applications/tools/web/src/ui.ts`
- `applications/tools/web/startup/loader.css`
- `src/utils/presentation_formats/README.md`
- `src/utils/presentation_formats/schemas/spt_1_0.json`
- `src/utils/presentation_formats/spt_animations.py`
- `src/utils/presentation_formats/spt_container.py`
- `src/utils/presentation_formats/spt_document.py`
- `src/utils/presentation_formats/spt_elements.py`
- `src/utils/presentation_formats/spt_embeds.py`
- `src/utils/presentation_formats/spt_interchange.py`
- `src/utils/presentation_formats/spt_operations.py`
- `src/utils/presentation_formats/spt_playback.py`
- `src/utils/presentation_formats/spt_rendering.py`
- `src/utils/presentation_formats/spt_styles.py`
- `src/utils/presentation_formats/spt_timeline.py`
- `src/utils/presentation_formats/spt_transitions.py`
- `src/utils/presentation_formats/spt_validation.py`
- `src/utils/presentation_formats/utils/spt_helpers.py`
