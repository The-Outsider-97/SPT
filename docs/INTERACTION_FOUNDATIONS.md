# SPT 03 — interaction foundations

This is a deliberately bounded first implementation, not completion of the full SPT 03 specification.

## Paired revisions

- SPT baseline: `512e2e37ed73ddef6ad3a8c2792e5a3f608c05455c252f088d5c1d25e9eb9a05` (main).
- SLAI baseline: `0f8ef3b7cfea917744da5c309ef49145c992e2e0` (SLAI-v.2.5).
- Companion branch: `The-Outsider-97/SLAI:spt-03-history-return`.
- App branch: `The-Outsider-97/SPT:spt-03-interaction-foundations`.

Use the companion native implementation with this app branch. No agent or agent-specific configuration changes are required.

## Authoring and playback

Select an object, open its existing inspector and use **On activation**. Choose a slide for an ordinary fixed link, or **Return to previous visit** to return to the actual preceding visit, including when a shared detail slide was entered from different origins. The return option is exposed only when the installed native format implementation advertises support.

The native record is `{"kind":"return"}`; a fixed link retains `{"slide_id":"<uuid>"}`. Both are inert declarative data. Return consumes the preceding history entry rather than stepping backwards through cues on the detail slide. It restores the origin's cue history and elapsed time in native playback; standalone HTML restores its sampled cue segment. Empty history produces a message/error without navigating. Normal Back retains its existing cue-first behavior. No history is persisted into the document. Older native readers must reject files requiring the new feature rather than silently discarding it.

Deck review checks reachability using fixed links and implicit advancement to the next visible slide. Hidden slides that have a link from a reachable slide are included. Unreached slides are advisories: they may be intentional reference slides. User-driven cycles are not errors. This is a conservative structural check, not a simulator or proof of reachability under every animation state.

Standalone HTML retains the return action. It rejects stale-frame activations, bounds visit history to 1,024 entries, and does not activate before the show starts. It retains the existing sampled playback engine. PDF, PNG and Markdown are static; PPTX and SVG report dynamic return as omitted rather than inventing a fixed target.

## Qualification

From the SLAI repository root, with the paired SPT checkout in `applications/spt`:

```sh
cd applications/spt
npm run typecheck
npm run build
cd ../..
python -m applications.spt.examples.make_branching_review
python -m pytest -q tests/presentation_formats/test_spt_history_return.py applications/spt/tests/test_review.py
python -m applications.spt.tests.browser
python -m applications.spt.release_check
```

The example generator produces an editable four-slide shared-detail review. Native regression tests cover two origins, origin cue restoration, empty history, stale sequence, malformed actions, feature negotiation, copy/undo/redo and static export loss. Browser tests cover the same branching path in the live and HTML viewers.

The paired checkout and full build were not available during this implementation session. These regression suites, the example generation and the release gate have not been executed. The changed distributed JS/HTML counterparts were edited alongside sources; the existing build manifest was not regenerated. A fresh build is mandatory before qualification or merging.

## Remaining scope

Typed variables, expression evaluation, general trigger/action dispatch, session data bindings, graph editor, scenario simulation, scored quiz/scenario examples, generalized interaction-aware AI proposals and comprehensive runtime resource/security/performance qualification remain open. No second expression evaluator, agent implementation or parallel playback architecture is introduced here.
