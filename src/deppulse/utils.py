"""Shared normalization helpers used across DepPulse modules."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime


def ensure_utc(dt: datetime) -> datetime:
    """Return a timezone-aware UTC datetime, treating naive input as UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def default_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def merge_previous_names(
    existing_names: Sequence[str],
    *,
    current_full_name: str,
    extra_names: Sequence[str] = (),
) -> list[str]:
    """Merge historical repository names, dropping blanks, the current name, and duplicates.

    Names keep first-seen order (case-insensitive comparison) so callers can persist a
    stable rename history without re-sorting it on every upsert.
    """
    current_key = current_full_name.strip().lower()
    merged: list[str] = []
    seen: set[str] = set()
    for raw in (*existing_names, *extra_names):
        name = raw.strip() if isinstance(raw, str) else ""
        if not name:
            continue
        key = name.lower()
        if key == current_key or key in seen:
            continue
        seen.add(key)
        merged.append(name)
    return merged


__all__ = ["default_now", "ensure_utc", "merge_previous_names"]
