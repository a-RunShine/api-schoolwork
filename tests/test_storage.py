"""Behavior tests for the SQLite cache store integration seam."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from deppulse.models import (
    AssessmentOutcome,
    HealthProfile,
    HealthVerdict,
    ManifestItemResult,
    ManifestScanResult,
    PackageMapping,
    PackageRef,
    QuotaStatus,
    RepoSnapshot,
)
from deppulse.storage import (
    DEFAULT_MAPPING_TTL_SECONDS,
    DEFAULT_REPOSITORY_TTL_SECONDS,
    DepPulseStore,
    is_fresh,
)

NOW = datetime(2026, 11, 25, 12, 0, 0, tzinfo=UTC)


def _mapping(**overrides: object) -> PackageMapping:
    defaults: dict[str, object] = {
        "ecosystem": "npm",
        "name": "request",
        "version": None,
        "version_key": "",
        "repo_host": "github.com",
        "repo_full_name": "request/request",
        "database_id": 211666,
        "monorepo_dir": None,
        "relation_provenance": "deps.dev",
        "is_deprecated": True,
        "deprecated_reason": "no longer maintained",
        "is_yanked": False,
        "advisory_ids": ["GHSA-1", "GHSA-2"],
        "homepage_url": "https://github.com/request/request",
        "source": "deps.dev",
        "fetched_at": NOW,
    }
    defaults.update(overrides)
    return PackageMapping(**defaults)


def _snapshot(**overrides: object) -> RepoSnapshot:
    defaults: dict[str, object] = {
        "database_id": 301,
        "node_id": "R_kgDOExample",
        "full_name": "old-owner/old-name",
        "previous_names": [],
        "description": "example",
        "language": "Python",
        "is_archived": False,
        "pushed_at": NOW - timedelta(days=3),
        "stars": 1200,
        "forks": 130,
        "has_issues_enabled": True,
        "open_issues": 10,
        "closed_issues": 90,
        "commits_4w": 42,
        "recent_human_commits": 20,
        "top_author_share": 0.4,
        "unique_human_authors": 5,
        "commit_window_days": 28.0,
        "fetched_at": NOW,
    }
    defaults.update(overrides)
    return RepoSnapshot(**defaults)


def _scan(scan_id: str = "scan-1", **overrides: object) -> ManifestScanResult:
    defaults: dict[str, object] = {
        "scan_id": scan_id,
        "manifest_type": "package.json",
        "filename": "package.json",
        "ecosystem": "npm",
        "total_packages": 1,
        "assessed_count": 1,
        "not_assessable_count": 0,
        "unmapped_count": 0,
        "flagged_count": 1,
        "unique_repos_count": 1,
        "degraded": False,
        "created_at": NOW,
        "assessed_at": NOW,
        "items": [
            ManifestItemResult(
                package=PackageRef(ecosystem="npm", name="request", version="2.88.2"),
                outcome=AssessmentOutcome(
                    status="assessed",
                    verdict=HealthVerdict(
                        score=82,
                        grade="良好",
                        grade_note="活跃维护，可以放心依赖。",
                        profile=HealthProfile(
                            activity=80, maintenance=70, community=60, freshness=50
                        ),
                        assessed_at=NOW,
                    ),
                ),
            )
        ],
        "quota": QuotaStatus(token_configured=False),
    }
    defaults.update(overrides)
    return ManifestScanResult(**defaults)


@pytest.fixture
def store(tmp_path) -> DepPulseStore:
    return DepPulseStore(tmp_path / "cache.db")


def test_store_enables_wal_and_foreign_keys(store: DepPulseStore) -> None:
    assert store.health_check() is True
    with store.connect() as conn:
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    assert journal_mode.lower() == "wal"
    assert foreign_keys == 1


def test_default_db_path_follows_environment(monkeypatch, tmp_path) -> None:
    target = tmp_path / "env-cache.db"
    monkeypatch.setenv("DEPPULSE_DB_PATH", str(target))
    env_store = DepPulseStore()
    assert env_store.db_path == target
    assert env_store.health_check() is True
    assert target.exists()


def test_is_fresh_boundaries() -> None:
    fetched = NOW - timedelta(hours=6)
    assert is_fresh(fetched, DEFAULT_REPOSITORY_TTL_SECONDS, NOW) is True
    assert is_fresh(fetched - timedelta(seconds=1), DEFAULT_REPOSITORY_TTL_SECONDS, NOW) is False
    naive_fetched = (NOW - timedelta(hours=1)).replace(tzinfo=None)
    assert is_fresh(naive_fetched, DEFAULT_MAPPING_TTL_SECONDS, NOW) is True
    assert is_fresh(NOW + timedelta(minutes=1), 1, NOW) is True


def test_mapping_roundtrip_and_ttl(store: DepPulseStore) -> None:
    mapping = _mapping()
    store.upsert_mapping(mapping)

    loaded = store.get_mapping("npm", "request")
    assert loaded is not None
    assert loaded == mapping
    assert store.mapping_is_fresh(mapping, now=NOW) is True
    assert store.mapping_is_fresh(mapping, now=NOW + timedelta(hours=25)) is False

    store.upsert_mapping(_mapping(deprecated_reason="updated reason"))
    reloaded = store.get_mapping("npm", "request")
    assert reloaded is not None
    assert reloaded.deprecated_reason == "updated reason"


def test_get_mapping_distinguishes_version_keys(store: DepPulseStore) -> None:
    store.upsert_mapping(_mapping(version="1.0.0", version_key="1.0.0"))
    store.upsert_mapping(_mapping(version="2.0.0", version_key="2.0.0"))

    assert store.get_mapping("npm", "request", "1.0.0").version == "1.0.0"
    assert store.get_mapping("npm", "request", "2.0.0").version == "2.0.0"
    assert store.get_mapping("npm", "request", "9.9.9") is None


def test_repository_roundtrip(store: DepPulseStore) -> None:
    snapshot = _snapshot()
    store.upsert_repository(snapshot)

    loaded = store.get_repository(301)
    assert loaded is not None
    assert loaded == snapshot
    assert store.repository_is_fresh(snapshot, now=NOW) is True
    assert store.repository_is_fresh(snapshot, now=NOW + timedelta(hours=7)) is False


def test_rename_appends_previous_name_without_duplicating(store: DepPulseStore) -> None:
    store.upsert_repository(_snapshot(full_name="old-owner/old-name"))

    renamed = store.upsert_repository(
        _snapshot(full_name="new-owner/new-name", fetched_at=NOW + timedelta(hours=1))
    )

    assert renamed.previous_names == ["old-owner/old-name"]
    stored = store.get_repository(301)
    assert stored is not None
    assert stored.full_name == "new-owner/new-name"
    assert stored.previous_names == ["old-owner/old-name"]

    again = store.upsert_repository(
        _snapshot(
            full_name="new-owner/new-name",
            previous_names=["old-owner/old-name", "older-owner/older-name"],
        )
    )
    assert again.previous_names == ["old-owner/old-name", "older-owner/older-name"]

    third = store.upsert_repository(
        _snapshot(full_name="third-owner/third-name", previous_names=["old-owner/old-name"])
    )
    assert third.previous_names == [
        "old-owner/old-name",
        "older-owner/older-name",
        "new-owner/new-name",
    ]


def test_get_repository_by_slug_matches_current_and_previous_names(store: DepPulseStore) -> None:
    store.upsert_repository(_snapshot(full_name="old-owner/old-name"))
    store.upsert_repository(_snapshot(full_name="new-owner/new-name"))

    assert store.get_repository_by_slug("new-owner/new-name").database_id == 301
    assert store.get_repository_by_slug("OLD-OWNER/OLD-NAME").database_id == 301
    assert store.get_repository_by_slug("nobody/unknown") is None


def test_save_get_and_list_scans(store: DepPulseStore) -> None:
    store.save_scan(_scan("scan-old", created_at=NOW - timedelta(days=2)))
    store.save_scan(_scan("scan-new", created_at=NOW, flagged_count=3))

    loaded = store.get_scan("scan-new")
    assert loaded is not None
    assert loaded.scan_id == "scan-new"
    assert loaded.flagged_count == 3
    assert loaded.items[0].package.name == "request"
    assert store.get_scan("missing") is None

    summaries = store.list_scans()
    assert [summary.scan_id for summary in summaries] == ["scan-new", "scan-old"]
    assert summaries[0].total_packages == 1
    assert len(store.list_scans(limit=1)) == 1


def test_scan_result_json_is_queryable_sqlite(tmp_path) -> None:
    path = tmp_path / "cache.db"
    store = DepPulseStore(path)
    store.save_scan(_scan())
    with sqlite3.connect(path) as conn:
        row = conn.execute(
            "SELECT manifest_type, result_json FROM manifest_scans WHERE scan_id = ?",
            ("scan-1",),
        ).fetchone()
    assert row[0] == "package.json"
    assert json.loads(row[1])["scan_id"] == "scan-1"

def _insert_legacy_scan(path, scan_id: str = "legacy", *, created_at: datetime = NOW) -> None:
    legacy = {
        "scan_id": scan_id,
        "manifest_type": "package.json",
        "filename": "package.json",
        "ecosystem": "npm",
        "total_packages": 1,
        "assessed_count": 1,
        "not_assessable_count": 0,
        "unmapped_count": 0,
        "flagged_count": 0,
        "unique_repos_count": 1,
        "degraded": False,
        "created_at": created_at.isoformat(),
        "assessed_at": created_at.isoformat(),
        "items": [
            {
                "package": {"ecosystem": "npm", "name": "request", "version": "2.88.2"},
                "status": "assessed",
                "verdict": {"assessable": True, "score": 82},
            }
        ],
        "quota": None,
    }
    with sqlite3.connect(path) as conn:
        conn.execute(
            """
            INSERT INTO manifest_scans (
                scan_id, manifest_type, filename, ecosystem, total_packages,
                assessed_count, not_assessable_count, unmapped_count, flagged_count,
                unique_repos_count, degraded, created_at, result_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                scan_id,
                "package.json",
                "package.json",
                "npm",
                1,
                1,
                0,
                0,
                0,
                1,
                0,
                created_at.isoformat(),
                json.dumps(legacy),
            ),
        )


def test_legacy_scan_payload_is_missing_instead_of_crashing(tmp_path) -> None:
    path = tmp_path / "cache.db"
    store = DepPulseStore(path)
    _insert_legacy_scan(path)

    assert store.get_scan("legacy") is None
    assert store.list_scans() == []


def test_list_scans_limit_counts_only_servable_rows(tmp_path) -> None:
    path = tmp_path / "cache.db"
    store = DepPulseStore(path)
    store.save_scan(_scan("old", created_at=NOW - timedelta(days=2)))
    store.save_scan(_scan("new", created_at=NOW))
    _insert_legacy_scan(path, "legacy", created_at=NOW + timedelta(days=1))

    assert [summary.scan_id for summary in store.list_scans(limit=2)] == ["new", "old"]
    assert [summary.scan_id for summary in store.list_scans(limit=1)] == ["new"]
    assert store.list_scans(limit=0) == []


def test_unsampled_human_commit_count_round_trips_as_none(store: DepPulseStore) -> None:
    store.upsert_repository(
        _snapshot(recent_human_commits=None, unique_human_authors=None, top_author_share=None)
    )

    stored = store.get_repository(301)

    assert stored is not None
    assert stored.recent_human_commits is None
    assert stored.unique_human_authors is None
    assert stored.top_author_share is None


def test_legacy_not_null_commit_column_is_relaxed_and_unsampled_zero_becomes_null(
    tmp_path,
) -> None:
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE repositories (
                database_id INTEGER PRIMARY KEY,
                node_id TEXT,
                full_name TEXT NOT NULL,
                previous_names_json TEXT NOT NULL DEFAULT '[]',
                description TEXT,
                language TEXT,
                is_archived INTEGER NOT NULL DEFAULT 0,
                pushed_at TEXT,
                stars INTEGER,
                forks INTEGER,
                has_issues_enabled INTEGER NOT NULL DEFAULT 1,
                open_issues INTEGER,
                closed_issues INTEGER,
                commits_4w INTEGER,
                recent_human_commits INTEGER NOT NULL DEFAULT 0,
                top_author_share REAL,
                unique_human_authors INTEGER,
                commit_window_days REAL,
                fetched_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO repositories (database_id, full_name, recent_human_commits, "
            "unique_human_authors, fetched_at) VALUES (7, 'legacy/unsampled', 0, NULL, ?)",
            (NOW.isoformat(),),
        )
        conn.execute(
            "INSERT INTO repositories (database_id, full_name, recent_human_commits, "
            "unique_human_authors, top_author_share, fetched_at) "
            "VALUES (8, 'legacy/measured', 0, 2, 0.5, ?)",
            (NOW.isoformat(),),
        )

    store = DepPulseStore(path)
    store.upsert_repository(
        _snapshot(database_id=9, full_name="fresh/repo", recent_human_commits=None)
    )

    assert store.get_repository(7).recent_human_commits is None
    assert store.get_repository(8).recent_human_commits == 0
    assert store.get_repository(9).recent_human_commits is None

