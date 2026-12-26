"""Universal Intermediate Representation (IR).

The IR is plain, immutable data that adapters consume. It deliberately does not
import or expose the Pydantic schema, so adapters never depend on the raw TOML
layout and the file format can evolve independently of target agents.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from middletic.doctor.secrets import ENV_REF, SENSITIVE_NAME, TOKEN_PATTERNS
from middletic.schema.config import MiddleticFile


def _safe_env_value(key: str, value: str) -> str:
    """Keep ${ENV_VAR} refs and safe non-secret literals; redact secret values to ${KEY}."""
    stripped = value.strip()
    if ENV_REF.match(stripped):
        return stripped
    if SENSITIVE_NAME.search(key) or any(pat.search(stripped) for _, pat in TOKEN_PATTERNS):
        return f"${{{key}}}"
    return stripped


@dataclass(frozen=True, slots=True)
class McpServerIR:
    name: str
    command: str
    args: tuple[str, ...] = ()
    env_keys: tuple[str, ...] = ()  # names only; values may be secrets
    env_safe: tuple[tuple[str, str], ...] = ()  # secret-safe mapping for native JSON configs


@dataclass(frozen=True, slots=True)
class RuleIR:
    name: str
    description: str = ""
    globs: tuple[str, ...] = ()
    always_apply: bool = True
    instructions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class HookIR:
    name: str
    event: str
    command: str
    matcher: str = ""
    description: str = ""


@dataclass(frozen=True, slots=True)
class SkillIR:
    name: str
    description: str
    trigger: str = ""
    steps: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class UniversalIR:
    project_name: str
    project_description: str = ""
    role: str = ""
    tone: str = ""
    explain_changes: bool = True
    confirm_destructive_actions: bool = True
    code_style: str = ""
    language: str = ""
    tests_required: bool = False
    test_command: str = ""
    branch_prefix: str = ""
    require_clean_worktree: bool = False
    allow: tuple[str, ...] = ()
    deny: tuple[str, ...] = ()
    native_configs: bool = False
    mcp_servers: tuple[McpServerIR, ...] = field(default_factory=tuple)
    rules: tuple[RuleIR, ...] = field(default_factory=tuple)
    hooks: tuple[HookIR, ...] = field(default_factory=tuple)
    skills: tuple[SkillIR, ...] = field(default_factory=tuple)


def build_ir(config: MiddleticFile) -> UniversalIR:
    """Lower a validated ``agent.toml`` model into the universal IR."""
    return UniversalIR(
        project_name=config.project.name,
        project_description=config.project.description.strip(),
        role=config.agent.role.strip(),
        tone=config.behavior.tone.strip(),
        explain_changes=config.behavior.explain_changes,
        confirm_destructive_actions=config.behavior.ask_before_destructive_actions,
        code_style=config.code.style.strip(),
        language=config.code.language.strip(),
        tests_required=config.testing.required,
        test_command=config.testing.command.strip(),
        branch_prefix=config.git.branch_prefix.strip(),
        require_clean_worktree=config.git.require_clean_worktree,
        allow=tuple(item.strip() for item in config.permissions.allow),
        deny=tuple(item.strip() for item in config.permissions.deny),
        native_configs=config.targets.native_configs,
        mcp_servers=tuple(
            McpServerIR(
                name=name,
                command=server.command,
                args=tuple(server.args),
                env_keys=tuple(sorted(server.env)),
                env_safe=tuple((k, _safe_env_value(k, server.env[k])) for k in sorted(server.env)),
            )
            for name, server in sorted(config.mcp.items())
        ),
        rules=tuple(
            RuleIR(
                name=name,
                description=rule.description.strip(),
                globs=tuple(g.strip() for g in rule.globs),
                always_apply=(
                    rule.always_apply if rule.always_apply is not None else (not rule.globs)
                ),
                instructions=tuple(i.strip() for i in rule.instructions),
            )
            for name, rule in sorted(config.rules.items())
        ),
        hooks=tuple(
            HookIR(
                name=name,
                event=hook.event,
                command=hook.command.strip(),
                matcher=hook.matcher.strip(),
                description=hook.description.strip(),
            )
            for name, hook in sorted(config.hooks.items())
        ),
        skills=tuple(
            SkillIR(
                name=name,
                description=skill.description.strip(),
                trigger=skill.trigger.strip(),
                steps=tuple(s.strip() for s in skill.steps),
            )
            for name, skill in sorted(config.skills.items())
        ),
    )
