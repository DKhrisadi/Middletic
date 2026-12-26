"""Cursor adapter: ``.cursor/rules/agent.mdc``, scoped rules, and optional ``mcp.json``."""

from __future__ import annotations

import json
from typing import Any

from middletic.adapters.json_merge import canonical_json
from middletic.adapters.markdown import MarkdownAdapter, render_rule_body
from middletic.capabilities.matrix import native_capabilities
from middletic.core.ir import UniversalIR


class CursorAdapter(MarkdownAdapter):
    name = "cursor"
    display_name = "Cursor"
    filename = ".cursor/rules/agent.mdc"
    capabilities = native_capabilities("cursor")

    def generate(self, ir: UniversalIR) -> dict[str, str]:
        has_scoped = any(r.globs for r in ir.rules)
        files: dict[str, str] = {
            self.filename: self.render_primary_body(ir, exclude_scoped_rules=has_scoped)
        }
        for rule in ir.rules:
            if rule.globs:
                files[f".cursor/rules/{rule.name}.mdc"] = render_rule_body(rule)

        if ir.native_configs and ir.mcp_servers:
            servers: dict[str, Any] = {}
            for srv in ir.mcp_servers:
                spec: dict[str, Any] = {"command": srv.command, "args": list(srv.args)}
                if srv.env_safe:
                    spec["env"] = dict(srv.env_safe)
                servers[srv.name] = spec
            files[".cursor/mcp.json"] = canonical_json({"mcpServers": servers}).strip()

        return files

    def create_file(self, ir: UniversalIR, filename: str, body: str) -> str:
        """Prefix new ``.mdc`` files with Cursor's YAML frontmatter outside the managed block."""
        if filename == self.filename:
            description = json.dumps(
                f"Middletic-managed project rules for {ir.project_name}", ensure_ascii=False
            )
            frontmatter = f"---\ndescription: {description}\nalwaysApply: true\n---\n\n"
            return frontmatter + super().create_file(ir, filename, body)

        if filename.startswith(".cursor/rules/") and filename.endswith(".mdc"):
            rule_name = filename.removeprefix(".cursor/rules/").removesuffix(".mdc")
            rule = next((r for r in ir.rules if r.name == rule_name), None)
            if rule:
                desc = json.dumps(
                    rule.description or f"Scoped rules for {rule.name}", ensure_ascii=False
                )
                globs_val = json.dumps(", ".join(rule.globs), ensure_ascii=False)
                always = "true" if rule.always_apply else "false"
                frontmatter = (
                    f"---\ndescription: {desc}\nglobs: {globs_val}\nalwaysApply: {always}\n---\n\n"
                )
                return frontmatter + super().create_file(ir, filename, body)

        return super().create_file(ir, filename, body)
