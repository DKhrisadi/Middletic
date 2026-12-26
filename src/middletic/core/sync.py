"""Planning, atomically applying, pruning, and cleaning a sync."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from middletic.adapters.base import (
    AgentAdapter,
    ManagedBlockError,
    is_json_target,
    remove_managed_block,
)
from middletic.adapters.registry import get_adapter
from middletic.core.ir import build_ir
from middletic.core.loader import ConfigError, parse_config
from middletic.drift.state import (
    AdapterRecord,
    FileRecord,
    State,
    load_state,
    save_state,
    sha256_bytes,
    sha256_text,
    state_path,
)


@dataclass(frozen=True, slots=True)
class FilePlan:
    target: str
    adapter: AgentAdapter
    filename: str
    path: Path
    body: str  # generated managed body (no delimiters for markdown; managed JSON for .json)
    existing: str | None  # None when the file does not exist
    updated: str  # full file content after sync

    @property
    def action(self) -> str:
        if self.existing is None:
            return "created"
        return "unchanged" if self.existing == self.updated else "updated"


@dataclass(frozen=True, slots=True)
class SyncPlan:
    root: Path
    config_hash: str
    files: tuple[FilePlan, ...]


@dataclass(frozen=True, slots=True)
class CleanAction:
    filename: str
    path: Path
    outcome: str  # "deleted", "stripped", "skipped"


def _atomic_write_text(path: Path, content: str) -> None:
    """Write ``content`` to ``path`` atomically via a sibling temp file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.middletic.tmp")
    try:
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise


def plan_sync(config_path: Path) -> SyncPlan:
    """Compute what a sync would write, without touching the disk.

    Raises ``ConfigError`` for a missing/invalid config and
    ``ManagedBlockError`` if an existing file has a malformed managed block or JSON.
    """
    try:
        data = config_path.read_bytes()
    except FileNotFoundError as exc:
        raise ConfigError(f"Config file not found: {config_path}") from exc
    except OSError as exc:
        raise ConfigError(f"Cannot read {config_path}: {exc}") from exc
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{config_path} is not valid UTF-8") from exc

    config = parse_config(text)
    ir = build_ir(config)
    root = config_path.resolve().parent

    plans: list[FilePlan] = []
    seen_files: dict[str, str] = {}
    for target_name in config.targets.enabled:
        adapter = get_adapter(target_name)
        for filename, body in adapter.generate(ir).items():
            if filename in seen_files:
                continue  # shared native file already planned by an earlier adapter
            seen_files[filename] = target_name
            path = root / filename
            existing = path.read_text(encoding="utf-8") if path.exists() else None
            try:
                updated = adapter.merge(ir, filename, body, existing or "")
            except ManagedBlockError as exc:
                raise ManagedBlockError(f"{filename}: {exc}") from exc
            plans.append(FilePlan(target_name, adapter, filename, path, body, existing, updated))
    return SyncPlan(root=root, config_hash=sha256_bytes(data), files=tuple(plans))


def build_state(plan: SyncPlan, last_sync: str) -> State:
    """State describing the files as they are after ``plan`` is applied."""
    adapters: dict[str, dict[str, FileRecord]] = {}
    versions: dict[str, str] = {}
    for fp in plan.files:
        parts = fp.adapter.split_file(fp.filename, fp.updated, fp.body)
        if parts is None:  # pragma: no cover - merge always yields a managed section
            raise ManagedBlockError(f"{fp.filename}: generated content has no managed block")
        block, outside = parts
        adapters.setdefault(fp.target, {})[fp.filename] = FileRecord(
            block_hash=sha256_text(block), outside_hash=sha256_text(outside)
        )
        versions[fp.target] = fp.adapter.version
    return State(
        last_sync=last_sync,
        config_hash=plan.config_hash,
        adapters={
            name: AdapterRecord(version=versions[name], files=files)
            for name, files in adapters.items()
        },
    )


def find_orphan_files(plan: SyncPlan, state: State | None) -> list[tuple[str, str]]:
    """Return ``[(target, filename)]`` recorded in ``state`` but absent from ``plan``."""
    if state is None:
        return []
    planned = {fp.filename for fp in plan.files}
    orphans: list[tuple[str, str]] = []
    for target_name, adapter_rec in state.adapters.items():
        for filename in adapter_rec.files:
            if filename not in planned and (plan.root / filename).exists():
                orphans.append((target_name, filename))
    return sorted(orphans)


def apply_sync(
    plan: SyncPlan, now: datetime | None = None, *, prune: bool = False
) -> tuple[State, list[CleanAction]]:
    """Atomically write changed files, optionally prune orphans, and persist state."""
    previous = load_state(plan.root)
    pruned: list[CleanAction] = []
    if prune and previous is not None:
        pruned = clean_files(plan, previous, orphans_only=True, dry_run=False, update_state=False)

    changed = any(a.outcome in {"deleted", "stripped"} for a in pruned)
    for fp in plan.files:
        if fp.action != "unchanged":
            changed = True
            _atomic_write_text(fp.path, fp.updated)

    stamp = (now or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")
    state = build_state(plan, stamp)
    if (
        not changed
        and previous is not None
        and previous.model_copy(update={"last_sync": stamp}) == state
    ):
        return previous, pruned
    save_state(plan.root, state)
    return state, pruned


def clean_files(
    plan: SyncPlan,
    state: State | None,
    *,
    orphans_only: bool = False,
    dry_run: bool = False,
    update_state: bool = True,
) -> list[CleanAction]:
    """Remove Middletic-managed content while preserving user-written text outside blocks."""
    actions: list[CleanAction] = []
    plan_by_file = {fp.filename: fp for fp in plan.files}

    targets_to_clean: list[tuple[str, FilePlan | None]] = []
    if orphans_only:
        for _, filename in find_orphan_files(plan, state):
            targets_to_clean.append((filename, None))
    else:
        seen: set[str] = set()
        for fp in plan.files:
            targets_to_clean.append((fp.filename, fp))
            seen.add(fp.filename)
        for _, filename in find_orphan_files(plan, state):
            if filename not in seen:
                targets_to_clean.append((filename, None))

    for filename, planned_fp in targets_to_clean:
        path = plan.root / filename
        if not path.exists():
            continue
        existing = path.read_text(encoding="utf-8")
        if planned_fp is not None:
            remaining = planned_fp.adapter.clean_file(filename, existing, planned_fp.body)
        elif is_json_target(filename):
            # Orphan JSON config without active body: skip safely rather than deleting user JSON
            actions.append(CleanAction(filename, path, "skipped"))
            continue
        else:
            remaining = remove_managed_block(existing)

        if remaining is None:
            if not dry_run:
                path.unlink()
            actions.append(CleanAction(filename, path, "deleted"))
        elif remaining != existing:
            if not dry_run:
                _atomic_write_text(path, remaining)
            actions.append(CleanAction(filename, path, "stripped"))
        else:
            actions.append(CleanAction(filename, path, "skipped"))

    if update_state and not dry_run and not orphans_only:
        sp = state_path(plan.root)
        if sp.exists():
            sp.unlink()
        if sp.parent.exists() and not any(sp.parent.iterdir()):
            sp.parent.rmdir()
    elif update_state and not dry_run and orphans_only and state is not None and actions:
        # Remove pruned orphan entries from state
        pruned_names = {a.filename for a in actions if a.outcome in {"deleted", "stripped"}}
        new_adapters: dict[str, AdapterRecord] = {}
        for tname, arec in state.adapters.items():
            kept = {
                fn: frec
                for fn, frec in arec.files.items()
                if fn not in pruned_names or fn in plan_by_file
            }
            if kept:
                new_adapters[tname] = AdapterRecord(version=arec.version, files=kept)
        save_state(
            plan.root,
            state.model_copy(update={"adapters": new_adapters}),
        )

    return actions
