"""Claude Code adapter: ``CLAUDE.md`` plus optional native config, rules, skills, and MCP JSON."""

from __future__ import annotations

import json
from typing import Any

from middletic.adapters.json_merge import canonical_json
from middletic.adapters.markdown import MarkdownAdapter, render_rule_body, render_skill_body
from middletic.capabilities.matrix import native_capabilities
from middletic.core.ir import UniversalIR

_CLAUDE_HOOK_EVENTS: dict[str, str] = {
    "pre_tool": "PreToolUse",
    "post_tool": "PostToolUse",
    "post_edit": "PostToolUse",
    "pre_commit": "PreToolUse",
    "stop": "Stop",
}


def _claude_permission_rule(entry: str) -> str:
    """Format a plain command into Claude Code's ``Bash(...)`` rule unless already tool-scoped."""
    stripped = entry.strip()
    if "(" in stripped and stripped.endswith(")"):
        return stripped
    return f"Bash({stripped}:*)"


def _build_claude_settings(ir: UniversalIR) -> dict[str, Any]:
    settings: dict[str, Any] = {}
    if ir.allow or ir.deny:
        perms: dict[str, list[str]] = {}
        if ir.allow:
            perms["allow"] = [_claude_permission_rule(item) for item in ir.allow]
        if ir.deny:
            perms["deny"] = [_claude_permission_rule(item) for item in ir.deny]
        settings["permissions"] = perms
    if ir.hooks:
        hooks_map: dict[str, list[dict[str, Any]]] = {}
        for hook in ir.hooks:
            event_key = _CLAUDE_HOOK_EVENTS.get(hook.event, "PostToolUse")
            matcher = hook.matcher
            if not matcher and hook.event == "post_edit":
                matcher = "Edit|Write"
            elif not matcher and hook.event == "pre_commit":
                matcher = "Bash"
            entry: dict[str, Any] = {
                "hooks": [{"type": "command", "command": hook.command}],
            }
            if matcher:
                entry["matcher"] = matcher
            hooks_map.setdefault(event_key, []).append(entry)
        settings["hooks"] = hooks_map
    return settings


def _build_mcp_json(ir: UniversalIR) -> dict[str, Any]:
    servers: dict[str, Any] = {}
    for srv in ir.mcp_servers:
        spec: dict[str, Any] = {"command": srv.command, "args": list(srv.args)}
        if srv.env_safe:
            spec["env"] = dict(srv.env_safe)
        servers[srv.name] = spec
    return {"mcpServers": servers}


class ClaudeAdapter(MarkdownAdapter):
    name = "claude"
    display_name = "Claude Code"
    filename = "CLAUDE.md"
    capabilities = native_capabilities("claude")

    def generate(self, ir: UniversalIR) -> dict[str, str]:
        files: dict[str, str] = {
            self.filename: self.render_primary_body(
                ir,
                exclude_scoped_rules=ir.native_configs,
                exclude_skills=ir.native_configs,
            )
        }
        if not ir.native_configs:
            return files

        for rule in ir.rules:
            if rule.globs:
                files[f".claude/rules/{rule.name}.md"] = render_rule_body(rule)

        for skill in ir.skills:
            files[f".claude/skills/{skill.name}/SKILL.md"] = render_skill_body(skill)

        settings = _build_claude_settings(ir)
        if settings:
            files[".claude/settings.json"] = canonical_json(settings).strip()

        if ir.mcp_servers:
            files[".mcp.json"] = canonical_json(_build_mcp_json(ir)).strip()

        return files

    def create_file(self, ir: UniversalIR, filename: str, body: str) -> str:
        if filename.startswith(".claude/rules/") and filename.endswith(".md"):
            rule_name = filename.removeprefix(".claude/rules/").removesuffix(".md")
            rule = next((r for r in ir.rules if r.name == rule_name), None)
            if rule and rule.globs:
                paths_yaml = "\n".join(f"  - {json.dumps(g)}" for g in rule.globs)
                frontmatter = f"---\npaths:\n{paths_yaml}\n---\n\n"
                return frontmatter + super().create_file(ir, filename, body)
        if filename.startswith(".claude/skills/") and filename.endswith("/SKILL.md"):
            skill_name = filename.removeprefix(".claude/skills/").removesuffix("/SKILL.md")
            skill = next((s for s in ir.skills if s.name == skill_name), None)
            if skill:
                desc = json.dumps(skill.description, ensure_ascii=False)
                frontmatter = f"---\nname: {skill.name}\ndescription: {desc}\n---\n\n"
                return frontmatter + super().create_file(ir, filename, body)
        return super().create_file(ir, filename, body)
