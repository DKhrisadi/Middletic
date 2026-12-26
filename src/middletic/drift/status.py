"""Drift detection: compare files on disk with recorded state and expected output."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from middletic.adapters.base import ManagedBlockError
from middletic.core.sync import FilePlan, SyncPlan, find_orphan_files
from middletic.drift.state import State, sha256_text


class FileState(StrEnum):
    SYNCED = "SYNCED"
    MISSING = "MISSING"  # file absent, or its managed block was removed
    BLOCK_EDITED = "BLOCK_EDITED"  # manual edits inside the managed block/keys
    STALE = "STALE"  # block untouched but differs from what the config generates
    MALFORMED = "MALFORMED"  # broken managed-block delimiters or invalid JSON
    ORPHAN = "ORPHAN"  # previously synced file for a target/rule no longer enabled


class Overall(StrEnum):
    SYNCED = "SYNCED"
    DRIFTED = "DRIFTED"


@dataclass(frozen=True, slots=True)
class FileStatus:
    target: str
    filename: str
    state: FileState
    outside_edited: bool  # manual edits outside the block (preserved by sync)
    detail: str


@dataclass(frozen=True, slots=True)
class StatusReport:
    overall: Overall
    config_changed: bool
    never_synced: bool
    last_sync: str | None
    files: tuple[FileStatus, ...]


def _file_status(fp: FilePlan, state: State | None) -> FileStatus:
    def make(file_state: FileState, detail: str, outside: bool = False) -> FileStatus:
        return FileStatus(fp.target, fp.filename, file_state, outside, detail)

    if fp.existing is None:
        return make(FileState.MISSING, "file does not exist")

    try:
        parts = fp.adapter.split_file(fp.filename, fp.existing, fp.body)
    except ManagedBlockError as exc:
        return make(FileState.MALFORMED, str(exc))
    if parts is None:
        return make(FileState.MISSING, "managed block was removed")

    block, outside = parts
    adapter_record = state.adapters.get(fp.target) if state else None
    record = adapter_record.files.get(fp.filename) if adapter_record else None
    outside_edited = record is not None and sha256_text(outside) != record.outside_hash
    block_hash = sha256_text(block)
    expected_parts = fp.adapter.split_file(fp.filename, fp.updated, fp.body)
    expected_hash = (
        sha256_text(expected_parts[0]) if expected_parts else sha256_text(fp.body.strip())
    )

    if record is not None and block_hash != record.block_hash:
        return make(
            FileState.BLOCK_EDITED,
            "manual edits inside the managed block (sync will overwrite them)",
            outside_edited,
        )
    if block_hash != expected_hash:
        return make(FileState.STALE, "managed block differs from current config", outside_edited)
    return make(FileState.SYNCED, "up to date", outside_edited)


def compute_status(plan: SyncPlan, state: State | None) -> StatusReport:
    """Classify every enabled target file, any orphan files, and the project as a whole.

    When ``state`` is absent (e.g. ``.middletic/`` is gitignored on a CI runner)
    the project still reports ``SYNCED`` if every generated file already matches
    ``agent.toml`` cleanly.
    """
    files_list: list[FileStatus] = [_file_status(fp, state) for fp in plan.files]
    for target_name, filename in find_orphan_files(plan, state):
        files_list.append(
            FileStatus(
                target=target_name,
                filename=filename,
                state=FileState.ORPHAN,
                outside_edited=False,
                detail=(
                    "target or rule no longer enabled "
                    "(run `agent sync --prune` or `agent clean --orphans-only`)"
                ),
            )
        )
    files = tuple(files_list)
    config_changed = state is not None and state.config_hash != plan.config_hash
    never_synced = state is None
    all_files_synced = bool(files) and all(f.state is FileState.SYNCED for f in files)
    drifted = config_changed or not all_files_synced
    return StatusReport(
        overall=Overall.DRIFTED if drifted else Overall.SYNCED,
        config_changed=config_changed,
        never_synced=never_synced,
        last_sync=state.last_sync if state else None,
        files=files,
    )
