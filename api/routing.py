"""One shared SLAI router with SPT session resolution and native error translation."""

from contextlib import contextmanager
from functools import wraps
from zipfile import BadZipFile

from applications.tools.errors import BadRequest, Conflict
from applications.tools.server import Router
from src.utils.spt import ConflictError, SPTError

from ..app.studio import Studio


ROUTES = Router()


@contextmanager
def _refusals():
    """What the format refuses is the request's fault, not the server's."""
    try:
        yield
    except ConflictError as exc:
        raise Conflict(str(exc)) from exc
    except (
        SPTError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        BadZipFile,
    ) as exc:
        raise BadRequest(str(exc)) from exc


def check_session(app, req):
    """Call under the deck lock before reading or publishing session-bound data."""
    app.check_session(req._spt_generation)


def route(method, path, *, locked=True):
    """``locked=False`` is for agent work, which takes the editor's lock only while it reads or changes the deck."""

    def decorate(fn):
        @wraps(fn)
        def guarded(app, req):
            sid = getattr(req, "params", {}).get("sid")
            if isinstance(app, Studio):
                # Resolve and capture identity atomically, but never hold the registry
                # lock while acquiring the deck lock (close/replace use the opposite order).
                with app.guard:
                    if app.closing:
                        raise Conflict("The application is closing.")
                    if sid is None and len(app.sessions) > 1 and path.partition("/")[0] not in {"document", "config", "uploads", "recovery", "templates", "home", "find"}:
                        raise Conflict("Choose a presentation session.")
                    app = app.resolve(sid)
                    generation = app.generation
            else:
                generation = sid if sid is not None else app.generation
            # One request owns this binding; slow handlers recheck it when capturing
            # or publishing document-specific data.
            req._spt_generation = generation
            with _refusals():
                with app.lock:
                    check_session(app, req)
                    if locked:
                        return fn(app, req)
                return fn(app, req)

        ROUTES.route(method, "/api/docs/{sid}/" + path)(guarded)
        return ROUTES.route(method, "/api/" + path)(guarded)

    return decorate
