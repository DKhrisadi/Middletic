"""Bootstrap ``agent.toml`` by inspecting existing project & AI-agent files."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tomli_w

from middletic.adapters.registry import ADAPTERS
from middletic.core.ir import _safe_env_value
from middletic.core.loader import parse_config


@dataclass(frozen=True, slots=True)
class ImportResult:
    toml_text: str
    sources: tuple[str, ...]


def _detect_project_metadata(root: Path) -> tuple[str, str, str, str, list[str]]:
    """Return ``(name, description, language, test_command, detected_sources)``."""
    name = root.resolve().name
    description = ""
    language = ""
    test_command = ""
    sources: list[str] = []

    pyproject = root / "pyproject.toml"
    if pyproject.exists():
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            proj = data.get("project", {})
            if isinstance(proj, dict):
                if isinstance(proj.get("name"), str) and proj["name"].strip():
                    name = proj["name"].strip()
                if isinstance(proj.get("description"), str):
                    description = proj["description"].strip()
            language = "Python"
            if "tool" in data and isinstance(data["tool"], dict) and "pytest" in data["tool"]:
                test_command = "pytest -q"
            sources.append("pyproject.toml")
        except (OSError, tomllib.TOMLDecodeError):
            pass

    package_json = root / "package.json"
    if package_json.exists():
        try:
            pkg = json.loads(package_json.read_text(encoding="utf-8"))
            if isinstance(pkg, dict):
                if isinstance(pkg.get("name"), str) and pkg["name"].strip() and not sources:
                    name = pkg["name"].strip()
                if isinstance(pkg.get("description"), str) and not description:
                    description = pkg["description"].strip()
                if not language:
                    deps = {
                        **(pkg.get("dependencies") or {}),
                        **(pkg.get("devDependencies") or {}),
                    }
                    language = "TypeScript" if "typescript" in deps else "JavaScript"
                scripts = pkg.get("scripts", {})
                if (
                    isinstance(scripts, dict)
                    and isinstance(scripts.get("test"), str)
                    and not test_command
                    and "no test specified" not in scripts["test"]
                ):
                    test_command = "npm test"
                sources.append("package.json")
        except (OSError, json.JSONDecodeError):
            pass

    if (root / "go.mod").exists() and not language:
        language = "Go"
        test_command = test_command or "go test ./..."
        sources.append("go.mod")

    if (root / "Cargo.toml").exists() and not language:
        language = "Rust"
        test_command = test_command or "cargo test"
        sources.append("Cargo.toml")

    if (root / "composer.json").exists() and not language:
        language = "PHP"
        test_command = test_command or "vendor/bin/phpunit"
        sources.append("composer.json")

    return name, description, language, test_command, sources


def _import_mcp_servers(root: Path, sources: list[str]) -> dict[str, dict[str, Any]]:
    mcp: dict[str, dict[str, Any]] = {}
    candidates = [
        (".mcp.json", "mcpServers"),
        (".cursor/mcp.json", "mcpServers"),
        (".gemini/settings.json", "mcpServers"),
        (".vscode/mcp.json", "servers"),
    ]
    for rel, key in candidates:
        path = root / rel
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        servers = data.get(key) if isinstance(data, dict) else None
        if not isinstance(servers, dict):
            continue
        found_any = False
        for srv_name, spec in servers.items():
            if not isinstance(spec, dict) or not isinstance(spec.get("command"), str):
                continue
            if srv_name in mcp:
                continue
            cmd = spec["command"].strip()
            if not cmd:
                continue
            args = (
                [str(a) for a in spec.get("args", [])] if isinstance(spec.get("args"), list) else []
            )
            env_raw = spec.get("env", {})
            env: dict[str, str] = {}
            if isinstance(env_raw, dict):
                for ek, ev in env_raw.items():
                    env[str(ek)] = _safe_env_value(str(ek), str(ev))
            entry: dict[str, Any] = {"command": cmd}
            if args:
                entry["args"] = args
            if env:
                entry["env"] = env
            mcp[str(srv_name)] = entry
            found_any = True
        if found_any:
            sources.append(rel)
    return mcp


def _strip_claude_bash_wrapper(rule: str) -> str:
    m = re.match(r"^Bash\((.+?)(?::\*)?\)$", rule.strip())
    return m.group(1).strip() if m else rule.strip()


def _import_claude_permissions(root: Path, sources: list[str]) -> tuple[list[str], list[str]]:
    path = root / ".claude" / "settings.json"
    if not path.exists():
        return [], []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return [], []
    perms = data.get("permissions") if isinstance(data, dict) else None
    if not isinstance(perms, dict):
        return [], []
    allow = [
        _strip_claude_bash_wrapper(str(x))
        for x in perms.get("allow", [])
        if isinstance(x, str) and x.strip()
    ]
    deny = [
        _strip_claude_bash_wrapper(str(x))
        for x in perms.get("deny", [])
        if isinstance(x, str) and x.strip()
    ]
    # Remove any accidental overlap (deny wins)
    deny_norm = {d.lower() for d in deny}
    allow = [a for a in allow if a.lower() not in deny_norm]
    if allow or deny:
        sources.append(".claude/settings.json")
    return list(dict.fromkeys(allow)), list(dict.fromkeys(deny))


def _detect_targets(root: Path, sources: list[str]) -> list[str]:
    found: list[str] = []
    for name, adapter in ADAPTERS.items():
        if (root / adapter.filename).exists():
            found.append(name)
            sources.append(adapter.filename)
    return found or ["claude"]


def import_project(root: Path) -> ImportResult:
    """Scan ``root`` for existing agent & build configs and emit a valid ``agent.toml``."""
    name, description, language, test_command, sources = _detect_project_metadata(root)
    targets = _detect_targets(root, sources)
    mcp = _import_mcp_servers(root, sources)
    allow, deny = _import_claude_permissions(root, sources)

    has_native = any(
        (root / rel).exists()
        for rel in (
            ".mcp.json",
            ".cursor/mcp.json",
            ".claude/settings.json",
            ".gemini/settings.json",
        )
    )

    doc: dict[str, Any] = {"project": {"name": name}}
    if description:
        doc["project"]["description"] = description
    if language:
        doc["code"] = {"language": language}
    if test_command:
        doc["testing"] = {"required": True, "command": test_command}
    if allow or deny:
        perms_doc: dict[str, list[str]] = {}
        if allow:
            perms_doc["allow"] = allow
        if deny:
            perms_doc["deny"] = deny
        doc["permissions"] = perms_doc
    targets_doc: dict[str, Any] = {"enabled": targets}
    if has_native:
        targets_doc["native_configs"] = True
    doc["targets"] = targets_doc
    if mcp:
        doc["mcp"] = mcp

    toml_text = tomli_w.dumps(doc)
    parse_config(toml_text)  # guarantee imported output passes strict schema validation
    return ImportResult(toml_text=toml_text, sources=tuple(dict.fromkeys(sources)))
