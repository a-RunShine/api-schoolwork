"""Behavior tests for the shared datetime and name-merge helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from deppulse.utils import default_now, ensure_utc, merge_previous_names


def test_ensure_utc_treats_naive_input_as_utc() -> None:
    naive = datetime(2026, 11, 25, 12, 0, 0)

    result = ensure_utc(naive)

    assert result.tzinfo is UTC
    assert result.hour == 12


def test_ensure_utc_converts_aware_offsets_to_utc() -> None:
    aware = datetime(2026, 11, 25, 20, 0, 0, tzinfo=timezone(timedelta(hours=8)))

    result = ensure_utc(aware)

    assert result.tzinfo is UTC
    assert result.hour == 12
    assert result.minute == 0


def test_default_now_is_timezone_aware_utc() -> None:
    now = default_now()

    assert isinstance(now, datetime)
    assert now.tzinfo is UTC


def test_merge_previous_names_excludes_current_and_dedupes_case_insensitively() -> None:
    merged = merge_previous_names(
        ["old/repo", "OLD/REPO", "older/repo"],
        current_full_name="new/repo",
        extra_names=["mid/repo", "old/repo", "new/repo"],
    )

    assert merged == ["old/repo", "older/repo", "mid/repo"]


def test_merge_previous_names_keeps_first_seen_order_without_existing() -> None:
    merged = merge_previous_names(
        [],
        current_full_name="canonical/repo",
        extra_names=["first/repo", "second/repo"],
    )

    assert merged == ["first/repo", "second/repo"]


def test_merge_previous_names_ignores_blank_and_case_variant_of_current() -> None:
    merged = merge_previous_names(
        ["CANONICAL/Repo", "  ", ""],
        current_full_name="canonical/repo",
    )

    assert merged == []
