# Production reliability (SPT 05)

This page says what SPT checks, how to re-run each check, and what has **not** been checked. It does not say the application is ready for
production. The decision for a given build is whatever `python -m applications.spt.release_check` prints (`ready`, `not_ready` or
`incomplete`) and the evidence file `RELEASE_EVIDENCE_SPT05.md` records one such run. Synthetic fixtures show that the mechanics work; they say nothing about quality on real decks.

## 1. SLAI and SPT are one pair

SPT is a client and a local server. The presentation engine, the file format and the agents live in SLAI (`src/utils/spt.py`,
`src/utils/presentation_formats/`). Neither works alone, so the pair has a written contract (`app/compat.py`, `CONTRACT_VERSION = 1`):

| What | Rule |
|---|---|
| File format | the engine must read format 1.0.0 up to (not including) major 3 |
| Operations | the 63 operations the client and server send must each be known to the engine |
| Capabilities | seven named capabilities (for example presenting, templates, data, keys) must be offered |

`python -m applications.spt --check` and the start-up findings run it. When the engine is older, newer, or absent, SPT stops with one
message that says which side to update (`FIX_ENGINE`, `FIX_SAME_PAIR`) instead of a traceback. A test (`tests/test_compat.py`) compares the contract with the operations found in the client and server
sources, so adding an operation without updating the contract fails the test suite. `SLAI-v.2.5` at `494bbe9` (a merged revert had removed the engine; SLAI PR #139 restored it in `f9a3304`) now gives the clear message instead of a traceback.

Pinning: record the two commit SHAs with every result. `release_check` does (`pair` in the JSON report).

## 2. The intermittent blank text after save and reopen

*Symptom:* now and then a text box was saved as a tab character.
*Cause:* after text was typed in the Text field, `addTextBox` waited for the insert and sizing requests and then opened the inline editor, which took keyboard focus. A Tab pressed in that gap went into the inline editor and replaced the typed text.
*Fix:* `addTextBox` does not open the editor when the person is typing in a field (`src/client/main.ts`).
*Evidence:* `test_typing_in_the_text_field_is_not_taken_over_by_the_editor_that_opens_for_a_new_text_box` holds the two requests in the page so the window is deterministic. It fails on the old code and passes on the new. A stress loop of the original scenario failed once in 9 to 25 runs before the fix and 0 of 60 after. 60 runs is evidence, not proof.

## 3. Release gates (`release_check.py`)

Gates, in order: `pair`, `tree`, `types`, `build`, `tracked`, `python`, `node`, `agents`.

* `ready` needs every gate to pass in strict mode. A skipped or missing mandatory gate gives `incomplete`; a failure gives `not_ready`. Only `ready` exits 0.
* `--quick` skips the slow gates and never says `ready` (`certifies_release: false`).
* `tree` fails on uncommitted changes, so a result always belongs to a commit. `build` compiles the client into a temporary folder and compares it with `dist/`; `tracked` fails when a file in `dist/` is not in git (this once hid five compiled modules).
* The JSON report holds platform, Python and Node versions, dependency versions, SHAs, test counts with skips and their reasons, each command, duration, and a SHA-256 for every file in `dist/`. `--report FILE` writes the same as markdown.
* Billing or quota failures of a hosted CI would be recorded as `failure_class: infrastructure`, not as a software failure. No hosted CI was run for this work.

## 4. Package integrity and the zlib decision

`tests/presentation_formats/test_spt_adversarial.py` (56 tests) opens deliberately bad packages: unsafe member names, symlinks, directories, encrypted members, names that differ only by case, bzip2 or lzma members, a decompression bomb, too many members, a lying size header, truncation, mismatched local and central headers, hostile JSON, an inventory that disagrees with the files, an unknown required feature, and seeded random mutations (6 seeds, 250 each). Each must be refused with an SPT error, never a crash or an unbounded allocation. The limits are 256 MB archive, 512 MB unpacked, 10 000 members, and a compression ratio over 1000 for members over 1 MB.

*zlib scope decision.* Writing a package is deterministic for one Python and zlib build. Two builds can produce different compressed bytes for the same document, and nothing in SPT depends on that: readers check the content digest and the inventory, not the compressor's output. The one test that compares bytes with a stored legacy file is skipped where the zlib build differs (zlib-ng here), and the skip says so.

## 5. Edit invariants

`test_spt_invariants.py` runs seeded random sequences (8 seeds of 120 steps, about 29 kinds of edit plus deliberately invalid ones) and checks after each step:

* a refused edit changes nothing (content, revision, undo history);
* an accepted edit moves the revision by exactly one, validates, saves and reopens to identical bytes, and every reference still resolves;
* undo and redo restore the content exactly;
* playing the show leaves the authored document and its revision untouched.

It found one defect: a malformed operation (for example alignment without an axis) escaped as a raw `KeyError`. All such cases are now a `ValidationError`.

## 6. Recovery

| Fault | What the test does | Result |
|---|---|---|
| Process killed while saving | SIGKILL at 40 seeded random moments inside `replace_file` | the file is the old or the new version, never torn |
| Disk full, failing fsync, replace or write | injected errors | the original is untouched; the next save succeeds |
| Catalog database full, locked, I/O error | injected on `record` | reported; an automatic copy returns nothing, a manual save raises |
| Catalog database damaged | garbage written over `studio.sqlite` | the file is kept as `studio.sqlite.damaged-<time>`, a new catalog starts, a warning is shown (it used to stop the app from starting) |
| Too many recovery copies | byte budget 1 GiB, 1 to 20 copies per session (default 5) | oldest go first, closed histories before open tabs, the newest copy per session is always kept |

*Loss window.* A recovery copy is made 2.0 s after the last edit. During continuous editing it is made at the autosave interval (default 60 s; 30 s to 1 h), because the 2 s wait restarts on every edit. Work done in that last interval can be lost if the whole machine stops.

*Not tested:* power loss or operating-system crash (fsync is checked only by injected errors), network or cloud-synced folders, antivirus or indexer locks on Windows, two SPT processes on one catalog.

## 7. Security qualification

`test_security_qualification.py` (27 tests) and two browser tests:

* all 170 routes refuse a request with no cookie, a wrong cookie, a foreign `Host`, a missing `X-SLAI-Spt` marker on writes, or a foreign `Origin`; `OPTIONS` is refused;
* static files: 15 traversal spellings, NUL bytes and over-long names are 404 (a NUL byte used to give a 500);
* private speaker notes are absent from the audience frame, the web export, PNG and PDF, and from PPTX and Markdown unless `notes` is asked for (PPTX used to include them when the option was absent);
* hostile text in slides is shown as text in the editor and in the exported page, with no script run and no dialog;
* 4000 seeded random expression trees and a list of known hostile expressions are evaluated within bounds.

## 8. Agents

`python -m applications.spt.tests.qualify_agents` starts the real server and exercises the Reader, Spelling, Grammar, Privacy and Provenance providers. With SLAI's dependencies installed all five answered and every check passed (proofreading finds "recieve" and "teh" and the corrections apply; the privacy scan finds an e-mail address, a card number and a phone number and reports itself as incomplete; the provenance ledger stays intact). Without `regex` the grammar provider reports itself unavailable with the reason, and proofreading lists only the spell checker; nothing stands in for it. Dutch proofreading needs SLAI Writer, which is not in the repository. The governed mode with a real Communication runtime was not exercised.

## 9. Performance (measured, one 2-core Linux machine, medians)

`python -m applications.spt.tests.benchmark_scale` and `benchmark_show_polling`.

* Cost grows linearly with the total number of objects: about 100 ms per 1000 objects for open, save and edit.
* 100 slides of 10 objects: open 116 ms, edit about 100 ms. 300 slides of 10: edit about 290 ms, recovery copy 950 ms. One slide with 1000 objects: draw 43 ms, edit and state 181 ms. 10 slides of 500 objects (5000 objects): open 657 ms, edit about 560 ms, undo 800 ms, recovery copy 1.6 s.
* A profile of one edit on 5000 objects: about two thirds of the time is copying the document, about half is validation (the two overlap). The undo stack no longer copies the replaced document a second time (10 to 15 % faster); the copy that makes an edit atomic and the validation are kept. `test_history_entries_are_never_shared_with_the_live_document` guards the change.
* Presenter polling (`show.ts`): 2.9 requests/s of about 420 bytes while the show is still, and a request every 65 ms while something moves. That is small, so the 16 ms / 350 ms schedule was left alone.
* Not measured: decks with real images, 3D models and sound; a slow disk; a browser on a low-end laptop. Decks above a few thousand objects will feel slow to edit.

## 10. Exports

`tests/test_exports.py` (40 tests): PPTX is a valid package with well-formed XML for each of the 17 example decks; the web page and the Markdown outline are whole documents and load nothing from the network; PDF has one page per picture, can be password-locked and the password is checked; PNG is one file or a zip with one picture per slide. Everything PowerPoint's writer leaves out must be named in the format's list of what is not kept: web links in text, blend modes and automatic events were not, and now are. SPT has no SVG export. The pictures in these tests are generated placeholders: how the slides look in a PDF or PNG, and whether PowerPoint, Keynote or a PDF viewer open the files without complaint, was **not** tested.

## 11. Platforms and accessibility

Everything above ran on Linux, Python 3.13.18 (SLAI declares `<3.13`, so this is outside its stated range), Node 22, Chromium. **Not tested:** Windows (the desktop this is used on), macOS, Firefox, Safari, a screen reader, high-contrast mode, touch. The existing keyboard and focus tests are run, but the accessibility of the editor and show has not been audited.

## 12. Re-running it

```
python -m applications.spt --check
python -m pytest -p no:cacheprovider tests/presentation_formats applications/spt/tests --continue-on-collection-errors -rfEs -q
PYTHONPATH=$PWD python applications/spt/tests/browser.py
PYTHONPATH=$PWD python -m applications.spt.tests.qualify_agents --json agents.json
python -m applications.spt.release_check --json release.json --report release.md
```
