"""Strict Pydantic models describing the ``agent.toml`` file format."""

from __future__ import annotations

import re
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class _Strict(BaseModel):
    """Base model: unknown keys are rejected, instances are immutable."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ProjectConfig(_Strict):
    name: str = Field(min_length=1, description="Human-readable project name.")
    description: str = Field(default="", description="Short summary of what the project does.")


class AgentSection(_Strict):
    role: str = Field(default="", description="Persona or role for the AI coding agent.")


class BehaviorConfig(_Strict):
    tone: str = Field(default="", description="Communication tone, e.g. concise or direct.")
    explain_changes: bool = Field(default=True, description="Ask agents to explain edits.")
    ask_before_destructive_actions: bool = Field(
        default=True, description="Require confirmation before destructive commands."
    )


class CodeConfig(_Strict):
    style: str = Field(default="", description="Coding conventions, formatters, and linters.")
    language: str = Field(default="", description="Primary programming language and version.")


class TestingConfig(_Strict):
    # Not a pytest test class despite the name.
    __test__ = False

    required: bool = Field(default=False, description="Whether tests are required for changes.")
    command: str = Field(default="", description="Shell command used to run the test suite.")

    @model_validator(mode="after")
    def _command_needed_when_required(self) -> Self:
        if self.required and not self.command.strip():
            raise ValueError("'command' must be set when 'required' is true")
        return self


class GitConfig(_Strict):
    branch_prefix: str = Field(default="", description="Prefix for new feature branches.")
    require_clean_worktree: bool = Field(
        default=False, description="Fail doctor checks when uncommitted changes exist."
    )


class PermissionsConfig(_Strict):
    allow: list[str] = Field(default_factory=list, description="Allowed tools or commands.")
    deny: list[str] = Field(default_factory=list, description="Prohibited tools or commands.")

    @field_validator("allow", "deny")
    @classmethod
    def _no_blank_entries(cls, value: list[str]) -> list[str]:
        if any(not item.strip() for item in value):
            raise ValueError("entries must be non-empty strings")
        return value

    @model_validator(mode="after")
    def _no_overlap(self) -> Self:
        allow_norm = {item.strip().lower(): item.strip() for item in self.allow}
        deny_norm = {item.strip().lower(): item.strip() for item in self.deny}
        overlap = sorted(allow_norm[k] for k in set(allow_norm) & set(deny_norm))
        if overlap:
            raise ValueError(f"entries cannot be both allowed and denied: {', '.join(overlap)}")
        return self


class McpServerConfig(_Strict):
    command: str = Field(min_length=1, description="Executable launching the MCP server.")
    args: list[str] = Field(default_factory=list, description="CLI arguments for the server.")
    env: dict[str, str] = Field(
        default_factory=dict,
        description="Environment variables (use ${ENV_VAR} references for secrets).",
    )


class RuleConfig(_Strict):
    """Custom project rule, optionally scoped to matching file globs."""

    description: str = Field(default="", description="Short description of when this rule applies.")
    globs: list[str] = Field(
        default_factory=list,
        description="File glob patterns for scoped rules, e.g. ['src/api/**/*.py'].",
    )
    always_apply: bool | None = Field(
        default=None,
        description="Override alwaysApply; defaults to true unless globs are specified.",
    )
    instructions: list[str] = Field(
        min_length=1, description="Concrete instruction bullets for this rule."
    )

    @field_validator("globs", "instructions")
    @classmethod
    def _non_blank_strings(cls, value: list[str]) -> list[str]:
        if any(not item.strip() for item in value):
            raise ValueError("entries must be non-empty strings")
        return value


HookEvent = Literal["pre_tool", "post_tool", "pre_commit", "post_edit", "stop"]


class HookConfig(_Strict):
    """Lifecycle hook executed automatically (or described as steps when degraded)."""

    event: HookEvent = Field(description="Lifecycle event that triggers this hook.")
    command: str = Field(min_length=1, description="Shell command to execute.")
    matcher: str = Field(default="", description="Optional tool or file glob matcher.")
    description: str = Field(default="", description="What the hook checks or enforces.")

    @field_validator("command")
    @classmethod
    def _non_blank_command(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("command must not be blank")
        return value


class SkillConfig(_Strict):
    """Reusable multi-step workflow/skill for coding agents."""

    description: str = Field(min_length=1, description="When and why to invoke this skill.")
    trigger: str = Field(default="", description="Optional slash command or phrase, e.g. /review.")
    steps: list[str] = Field(min_length=1, description="Ordered steps the agent should follow.")

    @field_validator("description")
    @classmethod
    def _non_blank_description(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("description must not be blank")
        return value

    @field_validator("steps")
    @classmethod
    def _non_blank_steps(cls, value: list[str]) -> list[str]:
        if any(not item.strip() for item in value):
            raise ValueError("steps must be non-empty strings")
        return value


TargetName = Literal["claude", "codex", "gemini", "cursor", "copilot", "windsurf", "cline"]


def _default_targets() -> list[TargetName]:
    return ["claude"]


class TargetsConfig(_Strict):
    enabled: list[TargetName] = Field(
        default_factory=_default_targets,
        description="Target agents to generate files for.",
    )
    native_configs: bool = Field(
        default=False,
        description=(
            "Also generate native enforced JSON/rule/skill config files "
            "(.mcp.json, .claude/settings.json, .cursor/mcp.json, .gemini/settings.json, etc.)."
        ),
    )

    @field_validator("enabled")
    @classmethod
    def _non_empty_unique(cls, value: list[TargetName]) -> list[TargetName]:
        if not value:
            raise ValueError("at least one target must be enabled")
        if len(set(value)) != len(value):
            raise ValueError("targets must be unique")
        return value


class MiddleticFile(_Strict):
    """Root model of ``agent.toml``."""

    project: ProjectConfig
    agent: AgentSection = Field(default_factory=AgentSection)
    behavior: BehaviorConfig = Field(default_factory=BehaviorConfig)
    code: CodeConfig = Field(default_factory=CodeConfig)
    testing: TestingConfig = Field(default_factory=TestingConfig)
    git: GitConfig = Field(default_factory=GitConfig)
    permissions: PermissionsConfig = Field(default_factory=PermissionsConfig)
    targets: TargetsConfig = Field(default_factory=TargetsConfig)
    mcp: dict[str, McpServerConfig] = Field(default_factory=dict)
    rules: dict[str, RuleConfig] = Field(default_factory=dict)
    hooks: dict[str, HookConfig] = Field(default_factory=dict)
    skills: dict[str, SkillConfig] = Field(default_factory=dict)

    @field_validator("rules", "hooks", "skills")
    @classmethod
    def _safe_identifier_keys(cls, value: dict[str, object]) -> dict[str, object]:
        for name in value:
            if not _SAFE_NAME.match(name):
                raise ValueError(
                    f"invalid identifier '{name}': use letters, digits, '.', '_', or '-'"
                )
        return value
