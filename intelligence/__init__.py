"""Governed, proposal-based assistance for SPT (workstreams SPT 01 and SPT 02).

Nothing in this package mutates a presentation. Analyzers and agent workflows return a :class:`~.proposals.Draft`;
the only way a draft reaches the deck is a person approving an exact subset of it (see ``proposals``), which is
then applied by the existing native, revision-checked transaction in ``app/studio.py``.
"""
