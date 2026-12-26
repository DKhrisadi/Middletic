"""Cline adapter: renders the IR as ``.clinerules``."""

from __future__ import annotations

from middletic.adapters.markdown import MarkdownAdapter
from middletic.capabilities.matrix import native_capabilities


class ClineAdapter(MarkdownAdapter):
    name = "cline"
    display_name = "Cline"
    filename = ".clinerules"
    capabilities = native_capabilities("cline")
