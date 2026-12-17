# Declarative session interactions

## Authoring
Requires the paired SLAI development branch carrying the native required feature `declarative-interactions-v1`. No agent changes are necessary.

1. Open a deck and choose **Interaction**. Create a variable of type number, boolean or text. Choose a mutable default, a read-only derived expression referring to earlier variables, or a read-only cell from an existing shared dataset.
2. Select an ordinary unlocked object. In its interaction editor, enable ordered action, add steps, optionally add a condition and alternative steps. Navigation, return and cue advancement must be last. The expression controls construct the native expression tree; no code or JSON input is executed.
3. Bind single-run display text or gate an object's visibility. The authored fallback remains intact.
4. Use the navigation graph to inspect directed linear, link, conditional and return edges. Filter slides, open a target or connect an object using drag or the keyboard-accessible Connect button. The graph is an adjacency-list view, not a free-layout thumbnail canvas; it displays up to 200 matching slides and 200 outgoing links per slide.
5. Rehearse from the current slide. The native show replays at most 64 events in reduced motion with a deterministic clock. Reset clears the event list. Rehearsal does not change the active show, deck, history or recovery state.

The variable manager reports authored usage counts. Validation is performed by a revision-bound dry run through the native document transaction, then the existing edit queue commits the same operations. Invalid or dangling references fail without partial edits.

## Examples

From the SLAI repository root, with the paired SPT checkout in applications/spt:

```powershell
python -m applications.spt.examples.make_branching_review
python -m applications.spt.examples.make_interaction_examples
```

The latter generates `interaction-quiz.spt` and `interaction-scenario.spt`. The quiz checks answers, avoids double scoring, gates explanation navigation and returns through visit history. The scenario combines illustrative dataset inputs (A: quality 90, economy 40; B: 60, 80) with selectable quality weights and derived scores. Native shapes form a discrete reactive bar display, not an arbitrary chart relayout. These are generators, not pre-generated verified binary decks.

## Contract and limits

- Existing fixed links and history returns remain valid; sequences run only on object activation. There is no implicit slide-enter, hover, cue-completion or variable-change event dispatch.
- Show-local values persist across visits, reset at show start, and never write back to the authored deck or source dataset. Derived and dataset values cannot be assigned. Bounds: 64 variables, 16 action steps per branch, expression depth 12 and 64 nodes, finite numbers within ±1e9, strings up to 1024 Unicode code points.
- Ordered assignments stage and recompute derived values. All bindings are preflighted before publishing the action. Conditional expressions are strictly typed. Missing values and divide-by-zero are errors. No arbitrary code, network or file execution.
- Text binding is limited to one paragraph/run. Visibility gates already-visible authored/animated objects. Bound objects cannot use typing/morph tracks or participate in slide morphs. Same-deck copies remap references; cross-deck paste of declarative actions or bindings is refused rather than silently dropping behavior. Whole-deck copies retain references.
- Offline HTML embeds authored session definitions and dataset snapshots used by the show. Do not treat authored conditions, answers or feedback as secrets. Native presenter session values are not in the audience frame, but this is a trusted local application, not remote authentication.
- Static formats use authored fallback values and report lost interactivity; they are not current-session captures. General chart/table relayout, sliders and text-entry controls are not supplied.

## Qualification

Starting revisions: SPT main `08a9597244b0c5b8582d7a1b2c224ea99611742f2c7ada0ea0fa929863a2cf03`; SLAI-v.2.5 `9a45d325980cbb1d3470169e950ea5457a6ff63c`. Both companion review branches are `spt-03-declarative-runtime`.

Executed in the development environment: isolated runtime strict TypeScript compilation, focused Node assertions for assignments, rollback, arithmetic, formatting and bindings, parsing of changed distributed JavaScript, and 17/17 shared vectors evaluated against the committed offline runtime. No native full integration, full editor typecheck, browser, hosted CI, performance, or security suite result is claimed. Repository checkout was unavailable due to network/DNS limitations. The distribution includes manually synchronized JS/HTML/CSS; it is not a verified fresh build and its build manifest must be regenerated.

Reproduce in a complete paired checkout:
```powershell
Push-Location applications/spt
npm run typecheck
npm run build
Pop-Location
python -m pytest -q tests/presentation_formats/test_spt_declarative.py applications/spt/tests/test_interaction_examples.py
node applications/spt/tests/interaction_runtime.mjs
python -m applications.spt.tests.browser
python -m applications.spt.release_check
```

Do not promote this branch to release readiness before resolving failures and running the paired regression suite. The browser cases exercise the generated quiz/scenario offline; full visual authoring and live dual-screen verification remain required.


## Automatic lifecycle events (automatic-interactions-v1)

Select an ordinary object, open Interaction, enable an ordered action and choose
Pointer/keyboard, On slide entry, On slide departure, On completed cue, or On
variable change. Variable change requires one watched variable ID; derived
variables may be watched. The object owns the rule but is not a clickable
control when an automatic trigger is selected. Its visual visibility does not
disable the authored rule. Remove the action to disable it.

Automatic rules support set, feedback and dismiss_feedback, conditions and
alternate lists. Navigate, return and cue are intentionally restricted to
manual activation: uncontrolled automatic navigation is not supported.
Rules are evaluated in the slide's stored object ownership order, not DOM
paint order. At most 32 automatic rules per slide and 16 steps per list.
Every rule runs at most once in an event batch; watches process net changes
from each completed action, even when a later action reverts the value. A
failed automatic batch publishes none of its staged values or feedback.
Manual action plus watched-variable rules is one atomic batch. Leave and
enter are independent batches; an error is reported without stranding playback.

Entry runs on start, jump, linear navigation and actual history return.
Leave runs before moving away and at end of show. A restored visit keeps
its cue position without replaying prior completion events. A fresh click
after stepping back may generate a new completion. Only a settled activated
cue (not initial arrival) emits cue_complete; muted tracks consume no click.
Advancing away before completion cancels the pending event. Live blanking
defers event dispatch until unblanked; pause freezes the native animation clock.
The offline player uses exported segment durations, including reduced-motion
delays. Offline samples represent settled sequential builds; native overlapping
rapid clicks remain a qualification concern. No timers run in the editor.

Graph shows automatic rules; rehearsal includes Wait 1s and automatic batch
trace. The native show trace is presenter-only and bounded to 128 entries.
Native frame polling does not replay a completed event, and a pending
automatic completion invalidates stale controls. The HTML player has no
private presenter surface; it displays a safe error message and logs details
locally. As with all portable HTML, authored rules and variable definitions
are embedded, not secret. SPT files declare the required feature; old native
readers reject them. SVG/PPTX report automatic-event loss explicitly; static
exports show authored fallback content, never execute automatic rules.
