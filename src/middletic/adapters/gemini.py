"""Gemini CLI adapter: ``GEMINI.md`` plus optional ``.gemini/settings.json``."""

from __future__ import annotations

from typing import Any

from middletic.adapters.json_merge import canonical_json
from middletic.adapters.markdown import MarkdownAdapter
from middletic.capabilities.matrix import native_capabilities
from middletic.core.ir import UniversalIR


class GeminiAdapter(MarkdownAdapter):
    name = "gemini"
    display_name = "Gemini CLI"
    filename = "GEMINI.md"
    capabilities = native_capabilities("gemini")

    def generate(self, ir: UniversalIR) -> dict[str, str]:
        files = super().generate(ir)
        if ir.native_configs and ir.mcp_servers:
            servers: dict[str, Any] = {}
            for srv in ir.mcp_servers:
                spec: dict[str, Any] = {"command": srv.command, "args": list(srv.args)}
                if srv.env_safe:
                    spec["env"] = dict(srv.env_safe)
                servers[srv.name] = spec
            files[".gemini/settings.json"] = canonical_json({"mcpServers": servers}).strip()
        return files
