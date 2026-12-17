# SPT application and API architecture

SPT is a local application using SLAI's headless native presentation engine and shared application tools. This split organizes the existing implementation; it is not a new web framework or a new native format.

```text
python -m applications.spt / applications.spt.app
    app/cli.py         (SLAI startup, CLI, local launch)
    app/runtime.py     (StudioServer and composition)
        api/           (one shared Router)
        app/studio.py  (Studio and Deck state)
            workspace.py, assistant.py, templates.py, review.py, share.py
            SLAI applications/tools, src/utils/spt.py and native subsystem
```

## Ownership

| Module | Responsibility |
| --- | --- |
| app/settings.py | One definition of application root, paths, appearance and runtime limits. |
| app/cli.py | Argument parsing, dependency checks, optional build/probe, native document opening, shared launch/serve. |
| app/runtime.py | Compose the existing LocalServer, Studio and router; persist and flush recovery on shutdown. |
| app/studio.py | Studio/Deck state, revision and generation checks, clipboard view, proposal lifecycle and audited native operations. |
| api/routing.py | Shared SLAI Router instance; common session selection, locking and native error translation. |
| api/documents.py | Document open/new/download, preview, appearance, image and upload endpoints. |
| api/workspace.py | Save, tab workspace, recovery, drafts, Home and find endpoints. |
| api/authoring.py | Native edit/clipboard, sound, export, shape, data and template endpoints. |
| api/assistant.py | Existing agent imports, review, proposal apply, privacy and provenance endpoints. |
| api/playback.py | Show start, presenter/audience frame and control endpoints. |

The root `server.py` is a compatibility facade of imported symbols, not an implementation. The root `__main__.py` and `app/__main__.py` delegate to the same CLI. Keep `workspace.py`, `assistant.py`, `templates.py`, `review.py`, `outline.py`, `share.py` and `sounds.py` as the existing focused services. Do not copy their code into app/ or api/.

## Extension rules

- Add HTTP handlers to their owning API module, using the existing `route` decorator. Its legacy and session-scoped aliases use the very same handler, lock and error translation. The two workspace-wide routes deliberately use the shared router directly, as before.
- Use app/studio.py for application session invariants and native transaction boundaries, existing domain modules for reusable presentation-specific services, and SLAI's headless SPT facade for native mutations, validation and playback. No API handler should bypass those boundaries or create its own document state.
- Keep shared server authentication, loopback restriction, request/response envelopes and startup in `applications.tools`. Do not add a competing API framework, an agent registry or application-specific agents.
- `api/__init__.py` imports route modules once in deterministic order. Application state does not import HTTP routes. The composition root imports both layers; avoid imports from api back into app/runtime.py or root server.py.
- Preserve the existing endpoint contract, revision/generation checks, data directories, browser build root and optional providers. Introduce incompatible changes only as an explicit versioned migration, with client and test changes.
- This is not a remote/multiplayer API and does not newly qualify SLAI Governance or multi-agent execution.

## Verification

Run the new boundaries and existing tests in a paired SLAI checkout:

```powershell
python -m pytest -q applications/spt/tests/test_app_api.py applications/spt/tests/test_tabs.py applications/spt/tests/test_review.py
python -m applications.spt.release_check
```

The regression suite exercises old imports, route identity, native revision/session isolation and server composition without agent loading. Static route parity was checked before commit; live execution is a separate release gate.


### Hardening invariants

The router binds the resolved generation under the registry lock and rechecks it under the deck lock. Slow document-bound handlers recheck the binding when capturing or publishing data; shared catalog reads remain shared. Registry locks are released before acquiring deck locks. Startup binds the shared loopback listener before constructing Studio, so port fallback does not restore the workspace twice. Shutdown is idempotent and marks Studio closing before flushing recovery; delayed proposal application is refused. This is not a full drain/cancellation mechanism for already-running provider or shared-catalog work.

Assistant proposal identities cannot overwrite a live preview, the stored envelope is a separate copy, and expiry/session state are rechecked after intent persistence. A successful native mutation invalidates all proposals before the response is rendered. The local audit accepts only the expected next revision for an applied outcome. Provenance claims require a matching event receipt and explicit mirror status; failure does not roll back an already-applied native edit.
