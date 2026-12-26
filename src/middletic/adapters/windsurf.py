"""Windsurf adapter: ``.windsurfrules`` plus optional scoped ``.windsurf/rules/*.md``."""

from __future__ import annotations

import json

from middletic.adapters.markdown import MarkdownAdapter, render_rule_body
from middletic.capabilities.matrix import native_capabilities
from middletic.core.ir import UniversalIR


class WindsurfAdapter(MarkdownAdapter):
    name = "windsurf"
    display_name = "Windsurf"
    filename = ".windsurfrules"
    capabilities = native_capabilities("windsurf")

    def generate(self, ir: UniversalIR) -> dict[str, str]:
        files: dict[str, str] = {
            self.filename: self.render_primary_body(ir, exclude_scoped_rules=ir.native_configs)
        }
        if ir.native_configs:
            for rule in ir.rules:
                if rule.globs:
                    files[f".windsurf/rules/{rule.name}.md"] = render_rule_body(rule)
        return files

    def create_file(self, ir: UniversalIR, filename: str, body: str) -> str:
        if filename.startswith(".windsurf/rules/") and filename.endswith(".md"):
            rule_name = filename.removeprefix(".windsurf/rules/").removesuffix(".md")
            rule = next((r for r in ir.rules if r.name == rule_name), None)
            if rule and rule.globs:
                globs_val = json.dumps(", ".join(rule.globs), ensure_ascii=False)
                frontmatter = f"---\ntrigger: glob\nglobs: {globs_val}\n---\n\n"
                return frontmatter + super().create_file(ir, filename, body)
        return super().create_file(ir, filename, body)
