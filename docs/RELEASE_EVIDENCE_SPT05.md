# SPT 05 release evidence · 17 December 2026

**Decision: INCOMPLETE. This is not a statement that SPT is ready for production, and it is not a statement that it is not.**

Every gate ran and none failed. The `python` gate is incomplete because two tests were skipped: one needs SLAI Writer's checking layer (`applications/slai_writer`), which is not in the checkout, and one compares bytes against a legacy file that this machine's zlib (zlib-ng) compresses differently. The tool reports `incomplete` rather than `ready` whenever a test is skipped, and I did not change that rule to get a green result.

The run below is the strict release check at SLAI `6e758c90be5729a1c2188a65783fa4cb8da07da6` (branch `claude/spt-05`, on top of the restore commit `7a5793c`) and SPT `1d54b60245168a6e53a4837e2eaad8050bca6ba8b4de5096ee1a62278cba9a78` (branch `claude/spt-05`, on `main` at `ee5584f…`). Later commits only reword the last line the tool prints and add this file. The two repositories were committed (the `tree` gate); SLAI's own tracked copy of `applications/spt` (120 files) was not the code tested. No hosted CI was run.

## Other evidence gathered by hand

| Check | Result |
| --- | --- |
| Save and reopen stress, the scenario that lost text | failed in about 1 of 9 to 25 runs before the fix; 60 of 60 passed after; the deterministic regression test fails on the old code |
| Mutation checks | a leaking refused edit fails the invariant test; removing the packaging protections fails the adversarial tests; letting `add_asset` write to a document on the undo stack fails the history test; deleting two loss-list entries fails the export test |
| Baseline before any change (unmodified SPT `ee5584f` with SLAI `main`) | 3 failed, 828 passed, 2 skipped: two stale tests and one real defect (the client did not compile) |
| Python 3.13.18 | outside SLAI's declared `<3.13` |

## Not verified

Windows and macOS; Firefox and Safari; any screen reader or high-contrast mode; opening exported files in PowerPoint, Keynote or a PDF viewer; the look of PDF and PNG exports from real slides; power loss and operating-system crash; network and cloud-synced folders; decks with real images, 3D models or sound at scale; governed mode with a real Communication runtime; Dutch proofreading (needs SLAI Writer); a hosted CI run; the vendored copy of SPT inside SLAI.

## Gate results

Mode: strict
Platform: Linux-6.18.44-fc-v2771-x86_64-with-glibc2.39; Python 3.13.18; zlib 1.3 (runtime 1.3.1.zlib-ng); Node v22.23.5; TypeScript Version 7.0.2
SLAI revision: 6e758c90be5729a1c2188a65783fa4cb8da07da6
SPT revision: 1d54b60245168a6e53a4837e2eaad8050bca6ba8b4de5096ee1a62278cba9a78
Client digest (dist/): f3e9d385f774b4f616d15dd92bdb6945adac27213f6a3e3a782578db65f9bf0f (63 files)
Dependencies: pytest 9.1.1, playwright 1.63.0, jsonschema 4.26.0, Pillow 13.0.0.post1, requests 2.34.2

| Gate | Status | Seconds |
| --- | --- | --- |
| pair | passed | 0.2 |
| tree | passed | 0.1 |
| types | passed | 1.1 |
| build | passed | 1.3 |
| tracked | passed | 0.0 |
| python | incomplete | 311.3 |
| node | passed | 81.8 |
| agents | passed | 30.1 |

### pair: passed

```
ok    Format version: 1.0.0
ok    Engine operations: all 63 operations SPT sends are known
ok    Engine capabilities: 7 required capabilities offered
```

### tree: passed

```
both repositories are committed
Note: SLAI also tracks 120 files under applications/spt; this run tested the SPT repository's copy, not those.
```

### types: passed

```
no type errors (1.1 s)
```

### build: passed

```
dist/ matches a fresh compile of the sources
```

### tracked: passed

```
all 63 files under dist/ are tracked
```

### python: incomplete
Command: `-m pytest -q -p no:cacheprovider -c /dev/null --rootdir=tests/presentation_formats --confcutdir=tests/presentation_formats -rsfE --junitxml=/tmp/tmp1zfye7h2/junit.xml tests/presentation_formats applications/spt/tests applications/tools/tests/test_server.py`
Tests 1016: passed 1014, failed 0, errors 0, skipped 2
- skipped test_spt_assistant::test_corrections_apply_to_title_text_and_notes_only_as_offered: needs SLAI Writer's checking layer (applications/slai_writer), which is not in this checkout
- skipped test_spt_package_contract::test_where_zlib_matches_the_legacy_package_is_rewritten_byte_for_byte: this zlib build deflates differently from the one that wrote the legacy fixture; test_a_rewritten_legacy_package_keeps_every_member_and_header carries the contract here

```
1014 passed, 2 skipped, 1 warning in 310.58s (0:05:10) (311.3 s)
SKIPPED [1] tests/presentation_formats/test_spt_assistant.py:160: needs SLAI Writer's checking layer (applications/slai_writer), which is not in this checkout
SKIPPED [1] tests/presentation_formats/test_spt_package_contract.py:82: this zlib build deflates differently from the one that wrote the legacy fixture; test_a_rewritten_legacy_package_keeps_every_member_and_header carries the contract here
```

### node: passed
Command: `applications/spt/tests/browser.py`

```
Timeline, synchronized colors and rotation, vertex recording and scrubbing passed
Numeric retiming, duplicate/delete, cubic path and direct Bezier handle editing passed
Zoomed file drop, multi-drop, SDRW previews, undo, deduplication, download and autosave passed
Restart recovery and cross-session asset reuse passed
Offline HTML, final geometry, typography, colors and native artwork passed
Review scope, native checks, field navigation, expiry and lazy agent status passed
(81.8 s, 20 stage summaries ending in passed)
```

### agents: passed
Command: `-m applications.spt.tests.qualify_agents`

```
5 of 5 capabilities working, checks failing: none (30.1 s)
```

Nothing here is evidence for platforms, assistive technology or office programs this run did not use.
