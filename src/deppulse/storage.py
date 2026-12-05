"""SQLite (WAL) cache store for DepPulse package mappings, repos, and scans."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from deppulse.models import (
    ManifestScanResult,
    ManifestScanSummary,
    PackageMapping,
    RepoSnapshot,
)
from deppulse.utils import default_now, ensure_utc, merge_previous_names

DEFAULT_MAPPING_TTL_SECONDS = 24 * 60 * 60
DEFAULT_REPOSITORY_TTL_SECONDS = 6 * 60 * 60

_SCHEMA = """
CREATE TABLE IF NOT EXISTS package_mappings (
    ecosystem TEXT NOT NULL,
    name TEXT NOT NULL,
    version_key TEXT NOT NULL,
    version TEXT,
    repo_host TEXT,
    repo_full_name TEXT,
    database_id INTEGER,
    monorepo_dir TEXT,
    relation_provenance TEXT,
    is_deprecated INTEGER NOT NULL DEFAULT 0,
    deprecated_reason TEXT,
    is_yanked INTEGER NOT NULL DEFAULT 0,
    yanked_reason TEXT,
    advisory_ids_json TEXT NOT NULL DEFAULT '[]',
    homepage_url TEXT,
    source TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (ecosystem, name, version_key)
);

CREATE TABLE IF NOT EXISTS repositories (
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
    recent_human_commits INTEGER,
    top_author_share REAL,
    unique_human_authors INTEGER,
    commit_window_days REAL,
    fetched_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_repositories_full_name ON repositories (full_name);

CREATE TABLE IF NOT EXISTS manifest_scans (
    scan_id TEXT PRIMARY KEY,
    manifest_type TEXT NOT NULL,
    filename TEXT,
    ecosystem TEXT,
    total_packages INTEGER NOT NULL DEFAULT 0,
    assessed_count INTEGER NOT NULL DEFAULT 0,
    not_assessable_count INTEGER NOT NULL DEFAULT 0,
    unmapped_count INTEGER NOT NULL DEFAULT 0,
    flagged_count INTEGER NOT NULL DEFAULT 0,
    unique_repos_count INTEGER NOT NULL DEFAULT 0,
    degraded INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    result_json TEXT NOT NULL
);
"""


_REPOSITORY_COLUMNS = (
    "database_id, node_id, full_name, previous_names_json, description, language, "
    "is_archived, pushed_at, stars, forks, has_issues_enabled, open_issues, closed_issues, "
    "commits_4w, recent_human_commits, top_author_share, unique_human_authors, "
    "commit_window_days, fetched_at"
)


def _relax_human_commits_nullable(conn: sqlite3.Connection) -> None:
    """Rebuild a legacy repositories table whose commit sample column forbade NULL.

    Older caches declared `recent_human_commits INTEGER NOT NULL DEFAULT 0`, which would
    reject the `None` that means "no commit history was sampled". Rows are preserved as-is;
    they age out of the repository TTL and are refetched with accurate sampling state.
    """
    columns = {row["name"]: row for row in conn.execute("PRAGMA table_info(repositories)")}
    column = columns.get("recent_human_commits")
    if column is None or not column["notnull"]:
        return
    conn.execute("DROP INDEX IF EXISTS idx_repositories_full_name")
    conn.execute("ALTER TABLE repositories RENAME TO repositories_legacy")
    conn.executescript(_SCHEMA)
    conn.execute(
        "INSERT INTO repositories (" + _REPOSITORY_COLUMNS + ") "
        "SELECT "
        "database_id, node_id, full_name, previous_names_json, description, language, "
        "is_archived, pushed_at, stars, forks, has_issues_enabled, open_issues, closed_issues, "
        "commits_4w, "
        # A legacy 0 with no author sample is the old "unsampled" coercion, not a measurement.
        "CASE WHEN recent_human_commits = 0 AND unique_human_authors IS NULL "
        "THEN NULL ELSE recent_human_commits END, "
        "top_author_share, unique_human_authors, commit_window_days, fetched_at "
        "FROM repositories_legacy"
    )
    conn.execute("DROP TABLE repositories_legacy")


def _iso(value: datetime) -> str:
    return ensure_utc(value).isoformat()


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value)


def is_fresh(fetched_at: datetime, ttl_seconds: int, now: datetime) -> bool:
    """Return True when a cached timestamp is still inside its TTL window."""
    age_seconds = (ensure_utc(now) - ensure_utc(fetched_at)).total_seconds()
    return age_seconds <= ttl_seconds


def _default_db_path() -> Path:
    return Path(os.environ.get("DEPPULSE_DB_PATH", "deppulse.db"))


class DepPulseStore:
    """Thin SQLite persistence layer for the DepPulse cache tables."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        *,
        mapping_ttl_seconds: int = DEFAULT_MAPPING_TTL_SECONDS,
        repository_ttl_seconds: int = DEFAULT_REPOSITORY_TTL_SECONDS,
    ) -> None:
        self.db_path = Path(db_path) if db_path is not None else _default_db_path()
        self.mapping_ttl_seconds = mapping_ttl_seconds
        self.repository_ttl_seconds = repository_ttl_seconds
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection with WAL and foreign-key enforcement applied."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(_SCHEMA)
            _relax_human_commits_nullable(conn)

    def health_check(self) -> bool:
        """Return True when the database answers a trivial query."""
        try:
            with self.connect() as conn:
                conn.execute("SELECT 1").fetchone()
        except sqlite3.Error:
            return False
        return True

    # -- package mappings -------------------------------------------------

    def upsert_mapping(self, mapping: PackageMapping) -> PackageMapping:
        """Insert or replace a package mapping keyed by (ecosystem, name, version_key)."""
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO package_mappings (
                    ecosystem, name, version_key, version, repo_host, repo_full_name,
                    database_id, monorepo_dir, relation_provenance, is_deprecated,
                    deprecated_reason, is_yanked, yanked_reason, advisory_ids_json,
                    homepage_url, source, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (ecosystem, name, version_key) DO UPDATE SET
                    version = excluded.version,
                    repo_host = excluded.repo_host,
                    repo_full_name = excluded.repo_full_name,
                    database_id = excluded.database_id,
                    monorepo_dir = excluded.monorepo_dir,
                    relation_provenance = excluded.relation_provenance,
                    is_deprecated = excluded.is_deprecated,
                    deprecated_reason = excluded.deprecated_reason,
                    is_yanked = excluded.is_yanked,
                    yanked_reason = excluded.yanked_reason,
                    advisory_ids_json = excluded.advisory_ids_json,
                    homepage_url = excluded.homepage_url,
                    source = excluded.source,
                    fetched_at = excluded.fetched_at
                """,
                (
                    mapping.ecosystem,
                    mapping.name,
                    mapping.version_key,
                    mapping.version,
                    mapping.repo_host,
                    mapping.repo_full_name,
                    mapping.database_id,
                    mapping.monorepo_dir,
                    mapping.relation_provenance,
                    int(mapping.is_deprecated),
                    mapping.deprecated_reason,
                    int(mapping.is_yanked),
                    mapping.yanked_reason,
                    json.dumps(mapping.advisory_ids),
                    mapping.homepage_url,
                    mapping.source,
                    _iso(mapping.fetched_at),
                ),
            )
        return mapping

    def get_mapping(
        self, ecosystem: str, name: str, version_key: str = ""
    ) -> PackageMapping | None:
        """Return the cached mapping for a package version key, if present."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM package_mappings
                WHERE ecosystem = ? AND name = ? AND version_key = ?
                """,
                (ecosystem, name, version_key),
            ).fetchone()
        if row is None:
            return None
        return PackageMapping(
            ecosystem=row["ecosystem"],
            name=row["name"],
            version=row["version"],
            version_key=row["version_key"],
            repo_host=row["repo_host"],
            repo_full_name=row["repo_full_name"],
            database_id=row["database_id"],
            monorepo_dir=row["monorepo_dir"],
            relation_provenance=row["relation_provenance"],
            is_deprecated=bool(row["is_deprecated"]),
            deprecated_reason=row["deprecated_reason"],
            is_yanked=bool(row["is_yanked"]),
            yanked_reason=row["yanked_reason"],
            advisory_ids=json.loads(row["advisory_ids_json"]),
            homepage_url=row["homepage_url"],
            source=row["source"],
            fetched_at=_parse_iso(row["fetched_at"]),
        )

    def mapping_is_fresh(
        self, mapping: PackageMapping, *, now: datetime | None = None
    ) -> bool:
        """Return True when a mapping is within the configured mapping TTL."""
        return is_fresh(
            mapping.fetched_at, self.mapping_ttl_seconds, now or default_now()
        )

    def mapping_is_fresh_by_key(
        self, ecosystem: str, name: str, version_key: str = "", *, now: datetime | None = None
    ) -> bool:
        """Return True when the stored mapping for a key is within its TTL."""
        mapping = self.get_mapping(ecosystem, name, version_key)
        return mapping is not None and self.mapping_is_fresh(mapping, now=now)

    # -- repositories -----------------------------------------------------

    def upsert_repository(self, snapshot: RepoSnapshot) -> RepoSnapshot:
        """Upsert a repository snapshot keyed by immutable numeric database_id."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT full_name, previous_names_json FROM repositories WHERE database_id = ?",
                (snapshot.database_id,),
            ).fetchone()
            previous_names = _merged_previous_names(row, snapshot)
            stored = snapshot.model_copy(update={"previous_names": previous_names})
            conn.execute(
                """
                INSERT INTO repositories (
                    database_id, node_id, full_name, previous_names_json, description,
                    language, is_archived, pushed_at, stars, forks, has_issues_enabled,
                    open_issues, closed_issues, commits_4w, recent_human_commits,
                    top_author_share, unique_human_authors, commit_window_days, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (database_id) DO UPDATE SET
                    node_id = excluded.node_id,
                    full_name = excluded.full_name,
                    previous_names_json = excluded.previous_names_json,
                    description = excluded.description,
                    language = excluded.language,
                    is_archived = excluded.is_archived,
                    pushed_at = excluded.pushed_at,
                    stars = excluded.stars,
                    forks = excluded.forks,
                    has_issues_enabled = excluded.has_issues_enabled,
                    open_issues = excluded.open_issues,
                    closed_issues = excluded.closed_issues,
                    commits_4w = excluded.commits_4w,
                    recent_human_commits = excluded.recent_human_commits,
                    top_author_share = excluded.top_author_share,
                    unique_human_authors = excluded.unique_human_authors,
                    commit_window_days = excluded.commit_window_days,
                    fetched_at = excluded.fetched_at
                """,
                (
                    stored.database_id,
                    stored.node_id,
                    stored.full_name,
                    json.dumps(stored.previous_names),
                    stored.description,
                    stored.language,
                    int(stored.is_archived),
                    _iso(stored.pushed_at) if stored.pushed_at is not None else None,
                    stored.stars,
                    stored.forks,
                    int(stored.has_issues_enabled),
                    stored.open_issues,
                    stored.closed_issues,
                    stored.commits_4w,
                    stored.recent_human_commits,
                    stored.top_author_share,
                    stored.unique_human_authors,
                    stored.commit_window_days,
                    _iso(stored.fetched_at),
                ),
            )
        return stored

    def get_repository(self, database_id: int) -> RepoSnapshot | None:
        """Return a cached repository snapshot by numeric database_id."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM repositories WHERE database_id = ?", (database_id,)
            ).fetchone()
        return _snapshot_from_row(row) if row is not None else None

    def get_repository_by_slug(self, full_name: str) -> RepoSnapshot | None:
        """Look up a repository by current or historical full_name (case-insensitive)."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM repositories
                WHERE lower(full_name) = lower(?)
                   OR EXISTS (
                       SELECT 1 FROM json_each(repositories.previous_names_json)
                       WHERE lower(json_each.value) = lower(?)
                   )
                LIMIT 1
                """,
                (full_name, full_name),
            ).fetchone()
        return _snapshot_from_row(row) if row is not None else None

    def repository_is_fresh(
        self, snapshot: RepoSnapshot, *, now: datetime | None = None
    ) -> bool:
        """Return True when a snapshot is within the configured repository TTL."""
        return is_fresh(
            snapshot.fetched_at, self.repository_ttl_seconds, now or default_now()
        )

    # -- manifest scans ---------------------------------------------------

    def save_scan(self, result: ManifestScanResult) -> ManifestScanResult:
        """Persist a completed manifest scan and its serialized result."""
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO manifest_scans (
                    scan_id, manifest_type, filename, ecosystem, total_packages,
                    assessed_count, not_assessable_count, unmapped_count, flagged_count,
                    unique_repos_count, degraded, created_at, result_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (scan_id) DO UPDATE SET
                    manifest_type = excluded.manifest_type,
                    filename = excluded.filename,
                    ecosystem = excluded.ecosystem,
                    total_packages = excluded.total_packages,
                    assessed_count = excluded.assessed_count,
                    not_assessable_count = excluded.not_assessable_count,
                    unmapped_count = excluded.unmapped_count,
                    flagged_count = excluded.flagged_count,
                    unique_repos_count = excluded.unique_repos_count,
                    degraded = excluded.degraded,
                    created_at = excluded.created_at,
                    result_json = excluded.result_json
                """,
                (
                    result.scan_id,
                    result.manifest_type,
                    result.filename,
                    result.ecosystem,
                    result.total_packages,
                    result.assessed_count,
                    result.not_assessable_count,
                    result.unmapped_count,
                    result.flagged_count,
                    result.unique_repos_count,
                    int(result.degraded),
                    _iso(result.created_at),
                    result.model_dump_json(),
                ),
            )
        return result

    def get_scan(self, scan_id: str) -> ManifestScanResult | None:
        """Return a full stored scan result by scan_id."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT result_json FROM manifest_scans WHERE scan_id = ?", (scan_id,)
            ).fetchone()
        if row is None:
            return None
        try:
            return ManifestScanResult.model_validate_json(row["result_json"])
        except ValidationError:
            # Rows written before the AssessmentOutcome contract are not servable.
            # Treat them as missing rather than turning a history request into a 500.
            return None

    def list_scans(self, limit: int = 20) -> list[ManifestScanSummary]:
        """Return servable scan summaries ordered newest first.

        Legacy rows whose stored result predates the AssessmentOutcome contract are
        skipped rather than listed and then failing on open. The limit caps the
        number of servable records; skipped rows do not fill it.
        """
        summaries: list[ManifestScanSummary] = []
        if limit <= 0:
            return summaries
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT scan_id, manifest_type, filename, ecosystem, total_packages,
                       assessed_count, not_assessable_count, unmapped_count, flagged_count,
                       unique_repos_count, degraded, created_at, result_json
                FROM manifest_scans
                ORDER BY created_at DESC, scan_id ASC
                """
            )
            for row in rows:
                if len(summaries) >= limit:
                    break
                try:
                    ManifestScanResult.model_validate_json(row["result_json"])
                except ValidationError:
                    continue
                summaries.append(
                    ManifestScanSummary(
                        scan_id=row["scan_id"],
                        manifest_type=row["manifest_type"],
                        filename=row["filename"],
                        ecosystem=row["ecosystem"],
                        total_packages=row["total_packages"],
                        assessed_count=row["assessed_count"],
                        not_assessable_count=row["not_assessable_count"],
                        unmapped_count=row["unmapped_count"],
                        flagged_count=row["flagged_count"],
                        unique_repos_count=row["unique_repos_count"],
                        degraded=bool(row["degraded"]),
                        created_at=_parse_iso(row["created_at"]),
                    )
                )
        return summaries


def _merged_previous_names(row: sqlite3.Row | None, snapshot: RepoSnapshot) -> list[str]:
    """Preserve historical names while appending a rename exactly once."""
    if row is None:
        return merge_previous_names(
            snapshot.previous_names, current_full_name=snapshot.full_name
        )
    existing: list[str] = json.loads(row["previous_names_json"])
    old_full_name = row["full_name"]
    extra: list[str] = list(snapshot.previous_names)
    if isinstance(old_full_name, str) and old_full_name:
        extra.append(old_full_name)
    return merge_previous_names(
        existing,
        current_full_name=snapshot.full_name,
        extra_names=extra,
    )


def _snapshot_from_row(row: sqlite3.Row) -> RepoSnapshot:
    return RepoSnapshot(
        database_id=row["database_id"],
        node_id=row["node_id"],
        full_name=row["full_name"],
        previous_names=json.loads(row["previous_names_json"]),
        description=row["description"],
        language=row["language"],
        is_archived=bool(row["is_archived"]),
        pushed_at=_parse_iso(row["pushed_at"]) if row["pushed_at"] else None,
        stars=row["stars"],
        forks=row["forks"],
        has_issues_enabled=bool(row["has_issues_enabled"]),
        open_issues=row["open_issues"],
        closed_issues=row["closed_issues"],
        commits_4w=row["commits_4w"],
        recent_human_commits=row["recent_human_commits"],
        top_author_share=row["top_author_share"],
        unique_human_authors=row["unique_human_authors"],
        commit_window_days=row["commit_window_days"],
        fetched_at=_parse_iso(row["fetched_at"]),
    )


__all__ = [
    "DEFAULT_MAPPING_TTL_SECONDS",
    "DEFAULT_REPOSITORY_TTL_SECONDS",
    "DepPulseStore",
    "is_fresh",
]
