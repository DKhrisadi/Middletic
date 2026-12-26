"""Tests for Middletic v0.2.0 features, bug fixes, native configs, and new CLI commands."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from middletic.cli.main import app
from middletic.core.loader import ConfigError, load_config, parse_config
from middletic.core.sync import plan_sync
from middletic.doctor.checks import Level, check_hooks, check_permissions, run_doctor
from middletic.doctor.secrets import scan
from middletic.drift.state import STATE_DIR, load_state
from middletic.drift.status import FileState, Overall, compute_status

runner = CliRunner()

RICH_TOML = """
[project]
name = "acme"
description = "Billing API."

[code]
language = "Python 3.12"

[testing]
required = true
command = "pytest -q"

[permissions]
allow = ["pytest", "terraform plan"]
deny = ["rm", "git push --force"]

[targets]
enabled = ["claude", "cursor", "gemini", "copilot", "windsurf", "cline"]
native_configs = true

[mcp.github]
command = "npx"
args = ["-y", "@modelcontextprotocol/server-github"]
env = { GITHUB_TOKEN = "ghp_supersecretvaluethatmustneverleak1234", LOG_LEVEL = "info" }

[rules.api]
description = "API route conventions"
globs = ["src/api/**/*.py"]
instructions = [
  "Validate all inputs with Pydantic.",
  "Return explicit status codes.",
]

[rules.general]
instructions = ["Keep functions under 40 lines."]

[hooks.lint]
event = "post_edit"
matcher = "Edit|Write"
command = "ruff check --fix ."
description = "Auto-lint modified files"

[skills.release]
description = "Cut a verified release"
trigger = "/release"
steps = [
  "Run pytest -q",
  "Tag the release commit",
]
"""


# --- CI status without .middletic/state.json ------------------------------


def test_status_synced_in_ci_when_state_dir_gitignored(tmp_path: Path) -> None:
    cfg = tmp_path / "agent.toml"
    cfg.write_text('[project]\nname = "ci-demo"\n[targets]\nenabled = ["claude", "codex"]\n')
    assert runner.invoke(app, ["sync", "-c", str(cfg)]).exit_code == 0

    # Simulate fresh CI checkout where .middletic/ was gitignored.
    shutil.rmtree(tmp_path / STATE_DIR)
    res = runner.invoke(app, ["status", "-c", str(cfg)])
    assert res.exit_code == 0
    assert "Status: SYNCED" in res.output

    # Stale generated file without state.json still fails CI.
    (tmp_path / "CLAUDE.md").write_text("<!-- middletic:start -->\nstale\n<!-- middletic:end -->\n")
    res_stale = runner.invoke(app, ["status", "-c", str(cfg)])
    assert res_stale.exit_code == 1
    assert "STALE" in res_stale.output


# --- Orphans, prune, clean, check, fail-on-edit ---------------------------


def test_orphan_detection_prune_and_clean(tmp_path: Path) -> None:
    cfg = tmp_path / "agent.toml"
    cfg.write_text('[project]\nname = "demo"\n[targets]\nenabled = ["claude", "codex"]\n')
    assert runner.invoke(app, ["sync", "-c", str(cfg)]).exit_code == 0
    assert (tmp_path / "AGENTS.md").exists()

    # Add hand-written notes to AGENTS.md, then disable codex.
    agents = tmp_path / "AGENTS.md"
    agents.write_text("# Team notes\n\n" + agents.read_text(encoding="utf-8"), encoding="utf-8")
    cfg.write_text('[project]\nname = "demo"\n[targets]\nenabled = ["claude"]\n')

    # Status reports AGENTS.md as ORPHAN.
    plan = plan_sync(cfg)
    report = compute_status(plan, load_state(tmp_path))
    assert report.overall is Overall.DRIFTED
    assert any(f.filename == "AGENTS.md" and f.state is FileState.ORPHAN for f in report.files)

    # --check exits 1 when orphan exists.
    assert runner.invoke(app, ["sync", "-c", str(cfg), "--check"]).exit_code == 1

    # --prune strips ONLY managed block from AGENTS.md and preserves Team notes.
    res = runner.invoke(app, ["sync", "-c", str(cfg), "--prune"])
    assert res.exit_code == 0
    assert "AGENTS.md: stripped (orphan)" in res.output
    assert agents.read_text(encoding="utf-8") == "# Team notes\n"

    # Now status is clean again.
    assert runner.invoke(app, ["status", "-c", str(cfg)]).exit_code == 0

    # `agent clean` deletes CLAUDE.md (no user notes) and cleans .middletic/.
    res_clean = runner.invoke(app, ["clean", "-c", str(cfg)])
    assert res_clean.exit_code == 0
    assert not (tmp_path / "CLAUDE.md").exists()
    assert not (tmp_path / STATE_DIR).exists()


def test_sync_fail_on_edit_protects_manual_block_changes(tmp_path: Path) -> None:
    cfg = tmp_path / "agent.toml"
    cfg.write_text('[project]\nname = "demo"\n')
    assert runner.invoke(app, ["sync", "-c", str(cfg)]).exit_code == 0

    claude = tmp_path / "CLAUDE.md"
    modified = claude.read_text(encoding="utf-8").replace("# demo", "# hand edited")
    claude.write_text(modified, encoding="utf-8")

    res = runner.invoke(app, ["sync", "-c", str(cfg), "--fail-on-edit"])
    assert res.exit_code == 1
    assert "refusing to overwrite" in res.output
    assert claude.read_text(encoding="utf-8") == modified


# --- Permission word-boundary & overlap hardening -------------------------


def test_permission_word_boundary_no_false_positive() -> None:
    cfg = parse_config(
        '[project]\nname = "x"\n[permissions]\nallow = ["terraform plan"]\ndeny = ["rm"]\n'
    )
    msgs = [c.message for c in check_permissions(cfg)]
    assert not any("conflicts" in m for m in msgs)


def test_permission_overlap_rejects_whitespace_and_case() -> None:
    with pytest.raises(ConfigError):
        parse_config(
            '[project]\nname = "x"\n[permissions]\nallow = [" Git Push "]\ndeny = ["git push"]\n'
        )


def test_doctor_git_scoped_to_subdirectory(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    sub = tmp_path / "packages" / "api"
    sub.mkdir(parents=True)
    cfg = sub / "agent.toml"
    cfg.write_text('[project]\nname = "api"\n[git]\nrequire_clean_worktree = true\n')
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(tmp_path),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-qm",
            "init",
        ],
        check=True,
    )
    # Unrelated dirty file at repo root should not fail subdir's doctor check.
    (tmp_path / "unrelated.txt").write_text("noise")
    checks = run_doctor(cfg)
    assert [c.level for c in checks if c.name == "git-clean"] == [Level.OK]

    # Dirty file INSIDE subdir triggers ERROR.
    (sub / "dirty.py").write_text("x = 1")
    checks_dirty = run_doctor(cfg)
    assert [c.level for c in checks_dirty if c.name == "git-clean"] == [Level.ERROR]
    assert any("dirty.py" in c.message for c in checks_dirty if c.name == "git-clean")


def test_expanded_secret_patterns() -> None:
    raw = {
        "mcp": {
            "a": {"env": {"V": "sk-ant-api03-1234567890abcdef"}},
            "b": {"env": {"V": "sk_live_1234567890abcdef1234"}},
            "c": {"env": {"V": "npm_abcdefghijklmnopqrstuvwxyz1234"}},
            "d": {"env": {"V": "pypi-AgEIcHlwaS5vcmcCJDEyMzQ1Njc4OTA"}},
            "e": {"args": ["https://alice:s3cr3tpass@example.com/db"]},
        }
    }
    found = {f.path for f in scan(raw)}
    assert found == {
        "mcp.a.env.V",
        "mcp.b.env.V",
        "mcp.c.env.V",
        "mcp.d.env.V",
        "mcp.e.args[0]",
    }


def test_check_hooks_warns_on_degraded_target_and_dangerous_cmd() -> None:
    cfg = parse_config(
        '[project]\nname = "x"\n[targets]\nenabled = ["gemini"]\n'
        '[hooks.bad]\nevent = "post_edit"\ncommand = "rm -rf /tmp/x"\n'
    )
    msgs = [c.message for c in check_hooks(cfg) if c.level is Level.WARN]
    assert any("potentially dangerous" in m for m in msgs)
    assert any("gemini cannot execute hooks" in m for m in msgs)


# --- Native JSON configs, scoped rules, hooks, skills, new adapters -------


def test_native_configs_rules_hooks_skills_and_json_preservation(tmp_path: Path) -> None:
    cfg = tmp_path / "agent.toml"
    cfg.write_text(RICH_TOML, encoding="utf-8")

    # Pre-populate user custom JSON keys that MUST survive sync.
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text(
        json.dumps({"model": "claude-opus-4", "theme": "dark"}, indent=2) + "\n",
        encoding="utf-8",
    )
    (tmp_path / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"manual": {"command": "node", "args": ["srv.js"]}}}, indent=2)
        + "\n",
        encoding="utf-8",
    )

    res = runner.invoke(app, ["sync", "-c", str(cfg)])
    assert res.exit_code == 0

    # Verify all expected instruction, scoped rule, skill, and native JSON files exist.
    expected_files = [
        "CLAUDE.md",
        ".claude/rules/api.md",
        ".claude/skills/release/SKILL.md",
        ".claude/settings.json",
        ".mcp.json",
        ".cursor/rules/agent.mdc",
        ".cursor/rules/api.mdc",
        ".cursor/mcp.json",
        "GEMINI.md",
        ".gemini/settings.json",
        ".github/copilot-instructions.md",
        ".github/instructions/api.instructions.md",
        ".vscode/mcp.json",
        ".windsurfrules",
        ".windsurf/rules/api.md",
        ".clinerules",
    ]
    for rel in expected_files:
        assert (tmp_path / rel).exists(), f"missing generated file {rel}"

    # Verify user's existing JSON keys survived merge & secret value NEVER leaked!
    settings = json.loads((tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert settings["model"] == "claude-opus-4"
    assert settings["theme"] == "dark"
    assert "Bash(pytest:*)" in settings["permissions"]["allow"]
    assert "Bash(rm:*)" in settings["permissions"]["deny"]
    assert "PostToolUse" in settings["hooks"]

    mcp = json.loads((tmp_path / ".mcp.json").read_text(encoding="utf-8"))
    assert "manual" in mcp["mcpServers"]
    assert mcp["mcpServers"]["github"]["env"]["GITHUB_TOKEN"] == "${GITHUB_TOKEN}"
    assert mcp["mcpServers"]["github"]["env"]["LOG_LEVEL"] == "info"
    assert "ghp_supersecret" not in (tmp_path / ".mcp.json").read_text(encoding="utf-8")

    # Gemini gets Hooks + Skills + Permissions degradation cautions.
    gemini_md = (tmp_path / "GEMINI.md").read_text(encoding="utf-8")
    assert "cannot run hooks automatically" in gemini_md
    assert "cannot load skills natively" in gemini_md
    assert "NOT enforced by tooling" in gemini_md

    # Idempotent status & second sync.
    assert runner.invoke(app, ["status", "-c", str(cfg)]).exit_code == 0

    # Editing an unmanaged JSON key preserves SYNCED + flags outside_edited.
    settings["theme"] = "light"
    (tmp_path / ".claude" / "settings.json").write_text(
        json.dumps(settings, indent=2) + "\n", encoding="utf-8"
    )
    st_res = runner.invoke(app, ["status", "-c", str(cfg)])
    assert st_res.exit_code == 0
    assert "outside the managed block" in st_res.output

    # Editing a managed JSON key triggers BLOCK_EDITED!
    settings["permissions"]["deny"] = []
    (tmp_path / ".claude" / "settings.json").write_text(
        json.dumps(settings, indent=2) + "\n", encoding="utf-8"
    )
    st_bad = runner.invoke(app, ["status", "-c", str(cfg)])
    assert st_bad.exit_code == 1
    assert ".claude/settings.json: BLOCK_EDITED" in st_bad.output

    # Clean preserves user's manual JSON keys and removes only Middletic's keys!
    assert runner.invoke(app, ["clean", "-c", str(cfg)]).exit_code == 0
    cleaned_settings = json.loads(
        (tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8")
    )
    assert cleaned_settings == {"model": "claude-opus-4", "theme": "light"}
    cleaned_mcp = json.loads((tmp_path / ".mcp.json").read_text(encoding="utf-8"))
    assert cleaned_mcp == {"mcpServers": {"manual": {"command": "node", "args": ["srv.js"]}}}


# --- agent schema & agent import ------------------------------------------


def test_cli_schema_stdout_and_file(tmp_path: Path) -> None:
    res = runner.invoke(app, ["schema"])
    assert res.exit_code == 0
    data = json.loads(res.output)
    assert data["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert "properties" in data
    assert {"project", "rules", "hooks", "skills", "mcp", "targets"} <= set(data["properties"])

    out = tmp_path / "agent.schema.json"
    res_file = runner.invoke(app, ["schema", "-o", str(out)])
    assert res_file.exit_code == 0
    assert json.loads(out.read_text(encoding="utf-8"))["properties"]["project"]


def test_cli_import_bootstraps_existing_repo(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "my-svc"\ndescription = "Order service."\n[tool.pytest.ini_options]\n',
        encoding="utf-8",
    )
    (tmp_path / "CLAUDE.md").write_text("# Existing\n", encoding="utf-8")
    (tmp_path / ".windsurfrules").write_text("# Existing\n", encoding="utf-8")
    (tmp_path / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "gh": {
                        "command": "npx",
                        "args": ["-y", "server-github"],
                        "env": {"GITHUB_TOKEN": "ghp_rawsecret1234567890abcdef"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text(
        json.dumps({"permissions": {"allow": ["Bash(pytest:*)"], "deny": ["Bash(rm -rf:*)"]}}),
        encoding="utf-8",
    )

    cfg = tmp_path / "agent.toml"
    res = runner.invoke(app, ["import", "-c", str(cfg)])
    assert res.exit_code == 0
    assert "Detected sources:" in res.output

    parsed = load_config(cfg)
    assert parsed.project.name == "my-svc"
    assert parsed.project.description == "Order service."
    assert parsed.code.language == "Python"
    assert parsed.testing.required is True and parsed.testing.command == "pytest -q"
    assert set(parsed.targets.enabled) == {"claude", "windsurf"}
    assert parsed.targets.native_configs is True
    assert parsed.mcp["gh"].env["GITHUB_TOKEN"] == "${GITHUB_TOKEN}"
    assert "ghp_rawsecret" not in cfg.read_text(encoding="utf-8")
    assert parsed.permissions.allow == ["pytest"]
    assert parsed.permissions.deny == ["rm -rf"]
