"""SPT HTTP adapters registered once, in the original route order.

The SLAI shared router and LocalServer remain the only transport implementation.
Importing this package registers routes but never creates a server or loads providers.
"""

from .routing import ROUTES
from . import documents, workspace, authoring, assistant, playback, smart, interactions

__all__ = ["ROUTES"]
