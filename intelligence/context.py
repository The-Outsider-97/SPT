"""A bounded, immutable projection of one presentation snapshot, limited to a scope.

Analyzers read this instead of serializing the document. It never carries asset bytes, and speaker notes and hidden
material are included only when the caller asks for them. ``fingerprint`` identifies exactly what was projected, so it
can key a cache: an edit outside the scope leaves it unchanged, an edit inside it (or to the theme or layouts) does not.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from hashlib import sha256
from types import MappingProxyType

from applications.tools.errors import BadRequest

MAX_SLIDES = 500
MAX_OBJECTS = 20_000
KINDS = ("selection", "slide", "slides", "section", "deck")


def freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({k: freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(freeze(v) for v in value)
    return value


def thaw(value):
    if isinstance(value, (dict, MappingProxyType)):
        return {k: thaw(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [thaw(v) for v in value]
    return value


def digest(value):
    return sha256(json.dumps(thaw(value), sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                             allow_nan=False).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Scope:
    kind: str = "deck"
    slide_ids: tuple = ()
    element_ids: frozenset = frozenset()

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict):
            raise BadRequest("Choose what to work on.")
        kind = data.get("kind", "deck")
        slides, ids = data.get("slide_ids", []), data.get("element_ids", [])
        if (kind not in KINDS or not isinstance(slides, list) or not isinstance(ids, list)
                or not all(isinstance(v, str) for v in [*slides, *ids])):
            raise BadRequest("Choose a selection, slides, a section or the whole deck.")
        if kind == "deck":
            return cls()
        if not slides or (kind in ("slide", "selection") and len(slides) != 1):
            raise BadRequest("Choose the slide to work on.")
        if kind == "selection" and not ids:
            raise BadRequest("Select one or more objects first.")
        return cls(kind, tuple(dict.fromkeys(slides)), frozenset(ids if kind == "selection" else ()))

    def describe(self):
        return {"kind": self.kind, "slide_ids": list(self.slide_ids), "element_ids": sorted(self.element_ids)}


@dataclass(frozen=True)
class Context:
    document_id: str
    revision: int
    scope: Scope
    canvas: object
    theme: object
    locale: str
    slides: tuple                      # frozen slide records, each with "number" and "elements"
    slide_total: int
    fingerprint: str
    extensions: object = field(default_factory=dict)

    def targets(self, slide):
        """The objects of ``slide`` that a task with this scope may change."""
        ids = self.scope.element_ids
        return tuple(e for e in slide["elements"] if not ids or e["id"] in ids)


def project(doc, scope, *, notes=False, hidden=True):
    rows = doc.query_slides(limit=None)
    order = [row["id"] for row in rows]
    chosen = list(order) if scope.kind == "deck" else [s for s in scope.slide_ids]
    missing = [s for s in chosen if s not in order]
    if missing:
        raise BadRequest("That slide is no longer in the presentation.")
    if len(chosen) > MAX_SLIDES:
        raise BadRequest(f"Choose at most {MAX_SLIDES} slides at a time.")
    slides, objects = [], 0
    for slide_id in chosen:
        record = doc.slide_details(slide_id)
        if not hidden and record["hidden"]:
            continue
        if scope.element_ids and not scope.element_ids <= set(record["object_ids"]):
            raise BadRequest("The selection contains objects from another slide.")
        if not notes:
            record["notes"] = []
        record.pop("comments", None)
        if not hidden:
            record["elements"] = [e for e in record["elements"] if e["visible"]]
        objects += len(record["elements"])
        if objects > MAX_OBJECTS:
            raise BadRequest("That is too many objects for one task. Choose fewer slides.")
        record["number"] = order.index(slide_id) + 1
        slides.append(record)
    shared = {"canvas": doc.compile_slide(order[0], authored=True)["canvas"], "theme": doc.theme,
              "layouts": doc.layouts, "margins": doc.margins, "guides": doc.guides}
    body = {"document": doc.document_id, "scope": scope.describe(), "slides": slides, **shared, "notes": notes}
    return Context(doc.document_id, doc.revision, scope, freeze(shared["canvas"]), freeze(shared["theme"]),
                   getattr(doc, "_data", {}).get("locale", "en"), freeze(slides), len(order), digest(body),
                   freeze({"margins": shared["margins"], "guides": shared["guides"]}))
