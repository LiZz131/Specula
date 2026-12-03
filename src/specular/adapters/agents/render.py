"""Text rendering for the stream hooks in agent modules.

The registry imports only the standard library, so this module does not import
``utils.text`` when the registry loads. Reading ``render.summary`` (or
``readable``, ``readable_fragment``, ``tool_summary``) imports it on first use,
as ``specular.adapters.utils.text`` or, when an adapter is run by path, as the
top-level ``utils.text`` beside ``agents``. Agent modules therefore call these
as ``render.summary(...)``, never ``from .render import summary``.
"""

from __future__ import annotations

from types import ModuleType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..utils.text import readable as readable
    from ..utils.text import readable_fragment as readable_fragment
    from ..utils.text import summary as summary
    from ..utils.text import tool_summary as tool_summary

_TEXT_NAMES = frozenset({"readable", "readable_fragment", "summary", "tool_summary"})


def _text() -> ModuleType:
    try:
        from ..utils import text
    except ImportError:  # Run by path: ``utils`` is a top-level package beside ``agents``.
        from utils import text  # type: ignore[import-not-found, no-redef]
    return text


def __getattr__(name: str) -> object:
    if name in _TEXT_NAMES:
        return getattr(_text(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
