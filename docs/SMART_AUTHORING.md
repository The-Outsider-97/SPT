# SPT 02 — deterministic authoring review (first implementation)

## Baseline and scope

- SPT main inspected: `444213e8e6a9a3056a48a8dc6fc0ff2a306cb08899c84f41832d89ebe39a4762`.
- SLAI main inspected: `c0205ede00679b7b19180d26098ee0f8b27a8b7e`. Its native SPT facade could not be found at `src/utils/spt.py`.
- Compatible SLAI branch inspected: `SLAI-v.2.5` at `800645d48c7799929ecc4d2bf51c66c51086f3b6`; this revision contains the native facade, renderer, style cascade, chart validator and timeline preview plan used here.
- No changes to SLAI, its agents, native schemas, the existing SPT 01 proposal boundary, client source or generated assets.

## Using the application

On **Assistant → Slide checks**, choose a deck, slide or selection. Existing check navigation points to the object. New findings start with Layout, Design, Data or Animation. These are review suggestions only: the checks do not edit the native document, create new effects or invoke an agent. Selection context includes unselected visible neighbours, but only selected objects receive findings. Existing lock and hidden metadata remains visible.

| Capability | Implemented | Not qualified |
| --- | --- | --- |
| Smart Layout | Authored world-frame outside-canvas and overlapping text-frame warnings. Uses native compiled commands, including parent transforms, scale, rotation and skew. Ignores decorative and connector targets; animated targets/morph destinations are excluded from geometric warnings. | These are rectangular envelope heuristics, not pixel or text-overflow tests. Effects, margins, clipping, protected regions, intent and actual text measurement are not fully assessed. No automatic optimization, thumbnail preview, constraints solver or Apply action. |
| Smart Design | WCAG relative luminance ratio for uniform opaque plain text on a solid background. Uses resolved native styles. Intersecting scene content, rich run formatting, and complex backgrounds/effects do not get a contrast score. | No accessibility certification, brand policy, theme variants or manual-review coverage report. 3:1 and 4.5:1 are review benchmarks, not universal presentation design requirements. |
| Smart Narrative | Deterministic Reader outline preserves flattened extracted link/markup strings, Markdown table rows/separators and fenced code in preview speaker notes; code does not become false slide headings. Continuation titles respect the existing 240-character bound; next-line lookahead is linear. Existing source file SHA and user-selected apply path remain. | No semantic planning, source-page attribution, structured original tables/equations or complete extraction loss report. Original documents may already have lost content in Reader extraction; the 60-slide cap remains. Model transformations remain unavailable. |
| Smart Animation | Finds overlapping replacement intervals for the same property using the native automatic-preview schedule (not a second scheduler). Muted tracks do not participate. | Does not infer live click timings, cross-property conflicts, visual path fidelity or generate effects. |
| Smart Data | Warnings for mixed declared units, positive bar/column axis minimum, repeated category labels, category/value count mismatch and additional pie/donut series. No values are coerced or modified. | No shared dataset resource or bindings; imported data is still the existing snapshot. No automatic refresh or chart generation. |

## Resource limits and caveats

Geometry review is limited to 64 scoped slides, each with at most 128 native objects and 128 compiled commands. A skipped scene marks the report incomplete using the existing truncated result flag. Structural, chart and timeline checks continue; the existing finding limit still applies. These are explicit implementation budgets, not measured performance targets. The native compiler may still do nontrivial work on complex charts within these limits. No background agent execution or external fetch is introduced.

All overlap and chart advice is heuristic; an intentional arrangement or label may be valid. A result with no warning is not evidence that every possible design or accessibility issue was checked. Solid-color contrast is calculated using the WCAG sRGB relative-luminance formula; see https://www.w3.org/TR/WCAG22/#contrast-minimum. The ratio is not a test of displayed text size or presentation viewing conditions.

## Verification

A local checkout could not be cloned because the container could not resolve github.com. GitHub repository reads and branch commits were available through the connector. Exact copies of the committed `smart_review.py` and `outline.py` were compared using length and a 64-bit FNV-1a checksum over source characters, then executed in isolation with pytest. **13 isolated cases passed** (0.08 s in the container; this is test-run duration, not a feature latency benchmark): rotated and skewed frames, contrast ratios, selection context, nonmutation, overlap deduplication, animated/decorative exclusions, contrast coverage, chart checks, Markdown source retention, unclosed code, title length and existing slide-cap behavior. These cases used plain scene dictionaries, not a live native editor or agent. The repository test module `tests/test_smart_review.py` additionally exercises native document integration and the native preview scheduler; it has not been run in the paired environment.

From a compatible SLAI root with SPT checked out under `applications/spt`:

```powershell
python -m pytest -q applications/spt/tests/test_smart_review.py applications/spt/tests/test_review.py
python -m applications.spt.release_check
```

Required before promoting to main: paired native tests, browser tests for Assistant scoped results, representative save/reopen and export regression, actual performance measurements and human review. No claim is made that the full SPT 02 acceptance criteria are met. Keep the existing SPT 01 local/governance distinction; do not activate unqualified agents.
