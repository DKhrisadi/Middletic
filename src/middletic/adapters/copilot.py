"""GitHub Copilot adapter: ``.github/copilot-instructions.md`` + scoped instructions & MCP."""

from __future__ import annotations

import json
from typing import Any

from middletic.adapters.json_merge import canonical_json
from middletic.adapters.markdown import MarkdownAdapter, render_rule_body
from middletic.capabilities.matrix import native_capabilities
from middletic.core.ir import UniversalIR


class CopilotAdapter(MarkdownAdapter):
    name = "copilot"
    display_name = "GitHub Copilot"
    filename = ".github/copilot-instructions.md"
    capabilities = native_capabilities("copilot")

    def generate(self, ir: UniversalIR) -> dict[str, str]:
        files: dict[str, str] = {
            self.filename: self.render_primary_body(ir, exclude_scoped_rules=ir.native_configs)
        }
        if not ir.native_configs:
            return files

        for rule in ir.rules:
            if rule.globs:
                files[f".github/instructions/{rule.name}.instructions.md"] = render_rule_body(rule)

        if ir.mcp_servers:
            servers: dict[str, Any] = {}
            for srv in ir.mcp_servers:
                spec: dict[str, Any] = {
                    "type": "stdio",
                    "command": srv.command,
                    "args": list(srv.args),
                }
                if srv.env_safe:
                    spec["env"] = dict(srv.env_safe)
                servers[srv.name] = spec
            files[".vscode/mcp.json"] = canonical_json({"servers": servers}).strip()

        return files

    def create_file(self, ir: UniversalIR, filename: str, body: str) -> str:
        if filename.startswith(".github/instructions/") and filename.endswith(".instructions.md"):
            rule_name = filename.removeprefix(".github/instructions/").removesuffix(
                ".instructions.md"
            )
            rule = next((r for r in ir.rules if r.name == rule_name), None)
            if rule and rule.globs:
                apply_to = json.dumps(",".join(rule.globs), ensure_ascii=False)
                frontmatter = f"---\napplyTo: {apply_to}\n---\n\n"
                return frontmatter + super().create_file(ir, filename, body)
        return super().create_file(ir, filename, body)
