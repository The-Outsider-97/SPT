"""Local visual editor and presenter for SLAI Presentation files."""

from pathlib import Path


def design_review():
    from src.utils.spt import SPTDocument

    return SPTDocument.open(
        Path(__file__).with_name("examples") / "courtyard-review.spt", mode="write"
    )
