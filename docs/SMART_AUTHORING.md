# Smart authoring (SPT 01 and SPT 02)

What the Smart tools do, what they rely on, and what they do not do. How to use them is in
[AUTHORING.md](AUTHORING.md#smart-tools); test evidence is in
[VERIFICATION.md](VERIFICATION.md#spt-01-and-spt-02-governed-smart-authoring--17-december-2026).

## One path for every change

```
capability ──> draft (changes + findings) ──> proposal (signed, bound to deck, revision, scope, policy)
                                                  │
                          person picks changes ──>│ preview: dry run on a copy, before/after, diff
                                                  │ approval = digest of that exact operation set
                                                  ▼
                                   apply: one native transaction, one undo step
```

No capability writes to a presentation. A deterministic tool, a document workflow and an agent all return a draft;
`intelligence/proposals.py` is the only route from a draft to the deck. A proposal stops applying when the deck, its
revision, the policy or the selected changes differ from what was previewed. Locked objects are not changed.

## Capabilities

`GET /api/smart` is the live inventory, including why something is unavailable. Listing it imports no agent.

| Capability | Id | How it works | Needs |
| --- | --- | --- | --- |
| Layout: arrange | `layout.arrange` | Measures frames; proposes alignment, spacing and moves back inside the margins | Nothing |
| Layout: titles | `layout.titles` | Aligns titles across slides to the most common position | Nothing |
| Design: review | `design.review` | Contrast on solid backgrounds, type sizes, font count; proposes readable colours | Nothing |
| Design: variants | `design.variants` | Restyles from a fixed set of palettes, or from brand colours you enter | Nothing |
| Narrative: review | `narrative.review` | Missing or repeated titles, dense slides, conclusion position, figures that disagree; proposes splits, moves to notes, reordering | Nothing |
| Animation: review | `animation.review` | Conflicting and very long sequences; proposes reveal sequences for lists and connected steps, and reduced motion | Nothing |
| Data: review | `data.review` | Truncated bar axes, mixed units, pie misuse, numbers in text that disagree with a chart | Nothing |
| Shared data | native `datasets` | Typed tables stored in the `.spt`, linked to charts, tables and text; editing the data updates what is linked | The matching SLAI revision |
| Slides from a document | `workflow.document` | Reader Agent, then an outline with source line numbers, Privacy Agent and proofreading on the outline, then slides as a proposal | Reader Agent. Privacy and proofreading are optional steps and are reported when they do not run |
| Workflow record | | Steps are recorded in the Planning Agent's `RevisionWorkflowStore` | Planning Agent package; otherwise the workflow runs in order without it, and says so |
| Provenance | | Applied agent proposals are written to a local outbox in the same step as the change, then mirrored under a stable event id | Provenance Agent for the mirror; the local record does not need it |

## Deliberately unavailable

These are listed in the inventory as unavailable. They have no button that pretends to work.

- **Rewriting and summarising with a model.** No qualified generation route exists for SPT.
- **Translation.** LANTRA is not qualified for this, and SPT does not substitute something else.
- **Evaluation, Reasoning and Spatial agents.** None currently exposes an operation that takes slide content and returns a
  result SPT could show honestly. The numeric and layout checks here are SPT's own and are not attributed to them.
- **Image generation and semantic image search.** Not implemented.

## Availability and probes

An agent package being importable does not make a capability work. `POST /api/smart/probe` runs a small real task
(parse a document, find a planted e-mail address, record and verify an audit event, flag a misspelling, analyse a
sentence) and reports `working` or the failure. Probes run only when asked.

## Policy

- `local` (default): a person starts each task and approves each change. No SLAI Governance decision is claimed.
- `SPT_AGENT_POLICY=governed`: agent-backed capabilities run only while an SLAI Communication runtime that requires
  execution records is installed. Otherwise they fail closed. An unrecognised value is treated as `governed`.

Deterministic tools, editing, saving and presenting do not depend on either mode.

## Privacy

Agent tasks receive the text in the chosen scope (selection, slide or deck), not the package. The privacy scan also
covers link addresses and dataset cells. E-mail and web addresses are removed from text before proofreading. Opening a
presentation starts no agent and fetches nothing.

## Limits

- Layout and overlap advice uses object frames. It does not measure rendered text, so it cannot promise text fits.
- Contrast is scored only where text sits on a solid colour. Images and gradients are reported as not scored.
- Narrative checks are rules over text and structure. They do not judge whether an argument is good.
- A document workflow reports line numbers in the text the Reader extracted, not page numbers, and it can only be as
  complete as that extraction. Figures missing from the planned slides are listed.
- Cancelling stops a task at the next step boundary. A model or parser call that is already running finishes first.
- Proposals are held in memory and expire. Restarting SPT discards unapplied proposals.
