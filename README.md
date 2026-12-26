<h1 align="center">middletic</h1>

<p align="center"><b>Configure your AI coding agents once. Sync everywhere.</b></p>

<p align="center">
One <code>agent.toml</code> → <code>CLAUDE.md</code>, <code>AGENTS.md</code>, <code>GEMINI.md</code>, <code>.cursor/rules</code>, <code>.github/copilot-instructions.md</code>, <code>.windsurfrules</code>, <code>.clinerules</code>, plus optional native MCP &amp; permission configs.
</p>

<p align="center">
  <img alt="agent sync terminal demo" src="docs/demo.svg">
</p>

<p align="center">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-blue">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green">
</p>

---

## The problem

Every AI coding agent wants its own instruction and config files, so rules, permissions, and MCP servers get copied around and drift apart:

| Agent          | Instruction file                  | Optional native configs (`native_configs = true`)                                                  |
| -------------- | --------------------------------- | -------------------------------------------------------------------------------------------------- |
| Claude Code    | `CLAUDE.md`                       | `.mcp.json`, `.claude/settings.json` (permissions + hooks), `.claude/rules/*.md`, `.claude/skills/*/SKILL.md` |
| Codex          | `AGENTS.md`                       | —                                                                                                  |
| Gemini CLI     | `GEMINI.md`                       | `.gemini/settings.json` (MCP)                                                                      |
| Cursor         | `.cursor/rules/agent.mdc`         | `.cursor/rules/<rule>.mdc` (scoped globs), `.cursor/mcp.json`                                      |
| GitHub Copilot | `.github/copilot-instructions.md` | `.github/instructions/<rule>.instructions.md`, `.vscode/mcp.json`                                  |
| Windsurf       | `.windsurfrules`                  | `.windsurf/rules/<rule>.md` (scoped globs)                                                         |
| Cline          | `.clinerules`                     | —                                                                                                  |

Change "run tests with `pytest`" or add a denied command in one place and forget the others, and your agents start disagreeing. **Write them once in `agent.toml`.**

## Quickstart (30 seconds)

```bash
pip install "git+https://github.com/DKhrisadi/Middletic.git"   # Python 3.11+
agent init                # answer 4 questions, get a valid agent.toml
# or bootstrap from an existing repository:
agent import              # detects CLAUDE.md, .mcp.json, pyproject.toml, package.json...
agent sync                # generate every enabled target file
```

Both `agent` and `middletic` are installed as CLI commands.

Then keep going:

```bash
agent diff                # preview what the next sync would change
agent status              # detect drift, manual edits, and orphan files (CI-friendly)
agent sync --prune        # sync and remove managed blocks for disabled targets
agent doctor              # schema, raw-secret, git, permission, and hook diagnostics
agent schema -o agent.schema.json  # JSON Schema for IDE autocomplete (Taplo / VS Code)
agent clean               # strip managed blocks cleanly while preserving your own notes
```

## How it works

```
                          ┌──────────────────────────┐
                          │        agent.toml        │   you edit this
                          └────────────┬─────────────┘
                                       │  parse + validate (pydantic)
                                       ▼
                          ┌──────────────────────────┐
                          │   Universal IR (typed)   │   agent-neutral, secret-safe
                          └────────────┬─────────────┘
                                       │  capability matrix + graceful degradation
       ┌─────────┬─────────┬───────────┼───────────┬──────────┬──────────┐
       ▼         ▼         ▼           ▼           ▼          ▼          ▼
    Claude     Codex    Gemini      Cursor      Copilot   Windsurf     Cline
   CLAUDE.md AGENTS.md GEMINI.md  agent.mdc   copilot..  .windsurf  .clinerules
   +.mcp.json          +settings  +mcp.json   +vscode    +rules/
   +settings.json                 +scoped mdc +instr/
```

A full-featured `agent.toml`:

```toml
[project]
name = "ledgerlite"
description = "FastAPI service that reconciles bank transactions."

[agent]
role = "Senior Python engineer who values small, typed, well-tested changes."

[code]
language = "Python 3.12"
style = "PEP 8 enforced by ruff; full type hints"

[testing]
required = true
command = "uv run pytest -q"

[permissions]
allow = ["uv run pytest"]
deny  = ["git push --force", "rm -rf"]

[targets]
enabled = ["claude", "codex", "gemini", "cursor", "copilot"]
native_configs = true

[mcp.github]
command = "npx"
args = ["-y", "@modelcontextprotocol/server-github"]
env = { GITHUB_PERSONAL_ACCESS_TOKEN = "${GITHUB_PERSONAL_ACCESS_TOKEN}" }

[rules.api]
description = "FastAPI route conventions"
globs = ["src/api/**/*.py"]
instructions = [
  "Validate request payloads with Pydantic v2 models.",
  "Never catch bare Exception in route handlers.",
]

[hooks.lint]
event = "post_edit"
matcher = "Edit|Write"
command = "ruff check --fix ."
description = "Auto-lint Python files after edits"

[skills.release]
description = "Prepare a tagged release safely"
trigger = "/release"
steps = [
  "Run the full test suite and verify zero failures.",
  "Update CHANGELOG.md and bump version in pyproject.toml.",
]
```

Full, production-style configs with exact generated outputs live in [`examples/python`](examples/python) and [`examples/laravel`](examples/laravel).

## Capability matrix

Agents differ in what they can enforce. When a target lacks native support for something you configured, middletic **never silently drops it**: the setting is kept as instructions and a prominent caution block is added.

| Agent    | instructions | rules       | mcp | hooks       | skills      | native permissions |
| -------- | :----------: | :---------: | :-: | :---------: | :---------: | :----------------: |
| claude   |      ✅      |     ✅      | ✅  |     ✅      |     ✅      |         ✅         |
| codex    |      ✅      | ⚠️ degrades | ✅  | ⚠️ degrades | ⚠️ degrades |         ✅         |
| gemini   |      ✅      | ⚠️ degrades | ✅  | ⚠️ degrades | ⚠️ degrades |    ⚠️ degrades     |
| cursor   |      ✅      |     ✅      | ✅  | ⚠️ degrades | ⚠️ degrades |    ⚠️ degrades     |
| copilot  |      ✅      |     ✅      | ✅  | ⚠️ degrades | ⚠️ degrades |    ⚠️ degrades     |
| windsurf |      ✅      |     ✅      | ✅  | ⚠️ degrades | ⚠️ degrades |    ⚠️ degrades     |
| cline    |      ✅      |     ✅      | ✅  | ⚠️ degrades | ⚠️ degrades |    ⚠️ degrades     |

Run `agent adapters` for the live matrix and `agent explain <target>` to see how each `agent.toml` key maps to a target.

## Managed blocks & safe native JSON merges

For Markdown files, middletic only ever writes between two HTML-comment markers:

```markdown
# My team's notes            ← yours, never touched

<!-- middletic:start -->
# ledgerlite
...generated from agent.toml...
<!-- middletic:end -->

## Local tips                ← yours, never touched
```

For native JSON files (`.mcp.json`, `.claude/settings.json`, `.cursor/mcp.json`, `.gemini/settings.json`, `.vscode/mcp.json`), middletic performs **non-destructive deep merges** on only the keys it manages—preserving your custom settings, themes, or manually configured MCP servers. All writes are atomic (`temp file + os.replace`), and secret-looking env values are automatically sanitized to `${ENV_VAR}` before leaving the IR.

State is tracked in `.middletic/state.json`. Even if `.middletic/` is `.gitignore`d on a CI runner, `agent status` exits `0` whenever all generated files match `agent.toml`.

## CLI reference

All commands accept `-c/--config PATH` (default `agent.toml`).

| Command                                            | What it does                                                                                             |
| -------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `agent init [--non-interactive]`                   | Create an `agent.toml`. Flags: `--name`, `--language`, `--test-command`, `--targets`, `--force`.         |
| `agent import [--force]`                           | Bootstrap `agent.toml` from existing project & AI-agent files (`CLAUDE.md`, `.mcp.json`, etc.).          |
| `agent validate`                                   | Check `agent.toml` against the strict schema.                                                            |
| `agent sync [--dry-run] [--check] [--prune] [--fail-on-edit]` | Generate or update every enabled target atomically and record state.                            |
| `agent diff [--json]`                              | Unified diffs of what `sync` would change. Never writes.                                                 |
| `agent status`                                     | `SYNCED` / `DRIFTED`; per-file `MISSING`, `BLOCK_EDITED`, `STALE`, `ORPHAN`. Exits 1 on drift.           |
| `agent clean [--orphans-only] [--dry-run]`         | Strip managed blocks / managed JSON keys while keeping hand-written user content.                        |
| `agent doctor`                                     | Schema, raw-secret detection, scoped git clean check, permission conflicts, and hook safety checks.      |
| `agent schema [-o PATH]`                           | Export JSON Schema for `agent.toml` (IDE autocomplete in VS Code / Taplo).                               |
| `agent adapters`                                   | Print the capability matrix.                                                                             |
| `agent explain <target>`                           | Explain how universal settings map to a target.                                                          |

### Use it in CI

```yaml
- run: pip install "git+https://github.com/DKhrisadi/Middletic.git"
- run: agent status   # fails if generated files are missing, stale, or hand-edited
- run: agent doctor   # fails on schema errors, secrets, or dirty worktree when required
```

## `agent.toml` reference

| Table                    | Keys                                                                                 |
| ------------------------ | ------------------------------------------------------------------------------------ |
| `[project]` (required)   | `name`, `description`                                                                |
| `[agent]`                | `role`                                                                               |
| `[behavior]`             | `tone`, `explain_changes`, `ask_before_destructive_actions`                          |
| `[code]`                 | `style`, `language`                                                                  |
| `[testing]`              | `required`, `command` (command is required when `required = true`)                   |
| `[git]`                  | `branch_prefix`, `require_clean_worktree`                                            |
| `[permissions]`          | `allow`, `deny` (normalized overlap rejected)                                        |
| `[targets]`              | `enabled` (`claude`, `codex`, `gemini`, `cursor`, `copilot`, `windsurf`, `cline`), `native_configs` (bool) |
| `[mcp.<server>]`         | `command`, `args`, `env`                                                             |
| `[rules.<name>]`         | `description`, `globs`, `always_apply`, `instructions`                               |
| `[hooks.<name>]`         | `event` (`pre_tool`, `post_tool`, `pre_commit`, `post_edit`, `stop`), `command`, `matcher`, `description` |
| `[skills.<name>]`        | `description`, `trigger`, `steps`                                                    |

## Contributing

New agent adapters and native config exporters are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Development

```bash
git clone https://github.com/DKhrisadi/Middletic && cd Middletic
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest
```

Golden outputs live in `tests/fixtures/golden/`; regenerate them with `UPDATE_GOLDEN=1 pytest tests/test_golden.py` and review the diff.

## License

[MIT](LICENSE)
