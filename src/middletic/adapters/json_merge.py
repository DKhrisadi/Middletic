"""Non-destructive structured JSON merge, split, and cleanup for native agent configs."""

from __future__ import annotations

import json
from typing import Any

from middletic.adapters.base import ManagedBlockError


def _parse_json_obj(raw: str, label: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ManagedBlockError(f"Invalid JSON in {label}: {exc}") from exc
    if not isinstance(data, dict):
        raise ManagedBlockError(f"Expected a JSON object at top level of {label}")
    return data


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for key, val in patch.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], val)
        else:
            merged[key] = val
    return merged


def _extract_managed_and_outside(
    full: dict[str, Any], template: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Partition ``full`` into keys present in ``template`` (managed) vs everything else."""
    managed: dict[str, Any] = {}
    outside: dict[str, Any] = {}
    for key, val in full.items():
        if key not in template:
            outside[key] = val
            continue
        tmpl_val = template[key]
        if isinstance(val, dict) and isinstance(tmpl_val, dict):
            sub_m, sub_o = _extract_managed_and_outside(val, tmpl_val)
            if sub_m:
                managed[key] = sub_m
            if sub_o:
                outside[key] = sub_o
        else:
            managed[key] = val
    return managed, outside


def canonical_json(obj: dict[str, Any]) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def merge_json_config(existing: str, managed_body: str, filename: str = "config.json") -> str:
    """Merge ``managed_body`` JSON object into ``existing`` JSON, preserving unrelated keys."""
    patch = _parse_json_obj(managed_body, f"generated {filename}")
    if not existing.strip():
        return canonical_json(patch)
    base = _parse_json_obj(existing, filename)
    return canonical_json(_deep_merge(base, patch))


def split_json_config(
    existing: str, managed_body: str, filename: str = "config.json"
) -> tuple[str, str]:
    """Return ``(managed_subset_json, outside_json)`` for drift hashing."""
    template = _parse_json_obj(managed_body, f"generated {filename}")
    full = _parse_json_obj(existing, filename)
    managed, outside = _extract_managed_and_outside(full, template)
    return canonical_json(managed).strip(), canonical_json(outside).strip()


def clean_json_config(
    existing: str, managed_body: str, filename: str = "config.json"
) -> str | None:
    """Remove Middletic-managed keys from ``existing`` JSON.

    Returns ``None`` if no user keys remain (file can be deleted).
    """
    template = _parse_json_obj(managed_body, f"generated {filename}")
    full = _parse_json_obj(existing, filename)
    _, outside = _extract_managed_and_outside(full, template)
    if not outside:
        return None
    return canonical_json(outside)
