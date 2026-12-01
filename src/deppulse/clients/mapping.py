"""Package-to-repository mapping via deps.dev v3 with versioned registry fallbacks."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from deppulse.models import PackageMapping, PackageRef
from deppulse.utils import default_now

DEPS_DEV_BASE = "https://api.deps.dev/v3"
NPM_REGISTRY_BASE = "https://registry.npmjs.org"
PYPI_BASE = "https://pypi.org/pypi"

SYSTEM_BY_ECOSYSTEM: dict[str, str] = {"npm": "NPM", "pypi": "PYPI", "go": "GO"}
GITHUB_HOST = "github.com"
PYPI_URL_KEY_PREFERENCE = ("source", "repository", "sourcecode", "github", "homepage")

_PEP753_SEPARATORS = re.compile(r"[-_. ]+")
_SCP_LIKE = re.compile(r"^(?:[^@/]+@)?([^:/]+\.[^:/]+):(.+)$")
_BARE_HOST = re.compile(r"^[\w.-]+\.[a-z]{2,}(?:/|$)", re.IGNORECASE)


def _pep753_key(key: str) -> str:
    """Normalize a project URL key following PEP 753 (strip punctuation, lowercase)."""
    return _PEP753_SEPARATORS.sub("", key).lower()


def normalize_repo_url(url: Any) -> tuple[str | None, str | None]:
    """Normalize a repository URL into a (host, owner/repo) pair.

    Handles git+https://, git+ssh://, ssh://git@, git://, git@host:owner/repo scp
    syntax, the npm github:owner/repo shorthand, and trailing .git suffixes.
    Non-GitHub hosts keep their full path so they stay distinct from GitHub.
    """
    if not isinstance(url, str):
        return None, None
    raw = url.strip()
    if not raw:
        return None, None

    if raw.lower().startswith("github:"):
        raw = "https://github.com/" + raw[len("github:") :].strip()
    elif raw.startswith("git+"):
        raw = raw[4:]
    elif raw.startswith("git@"):
        match = _SCP_LIKE.match(raw)
        if match is None:
            return None, None
        raw = "https://" + match.group(1) + "/" + match.group(2)

    if "://" not in raw:
        scp = _SCP_LIKE.match(raw)
        if scp is not None:
            raw = "https://" + scp.group(1) + "/" + scp.group(2)
        elif _BARE_HOST.match(raw):
            raw = "https://" + raw
        else:
            return None, None

    parsed = urlsplit(raw)
    host = (parsed.hostname or "").lower()
    if not host:
        return None, None

    path = parsed.path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    segments = [segment for segment in path.split("/") if segment]
    if not segments:
        return None, None

    if host == "github.com":
        if len(segments) < 2:
            return None, None
        full_name = segments[0] + "/" + segments[1]
    elif len(segments) >= 2:
        full_name = "/".join(segments)
    else:
        full_name = segments[0]
    return host, full_name


def deduplicate_repo_slugs(
    mappings: list[PackageMapping],
) -> dict[str, list[PackageMapping]]:
    """Group packages pointing at the same GitHub owner/repo (case-insensitive)."""
    groups: dict[str, list[PackageMapping]] = {}
    for mapping in mappings:
        host = (mapping.repo_host or "").lower()
        full_name = (mapping.repo_full_name or "").strip().strip("/")
        if host != "github.com" or not full_name:
            continue
        groups.setdefault(full_name.lower(), []).append(mapping)
    return groups


def _extract_npm_repository(repository: Any) -> tuple[str | None, str | None]:
    if isinstance(repository, str):
        return (repository or None), None
    if isinstance(repository, dict):
        url = repository.get("url")
        directory = repository.get("directory")
        return (
            url if isinstance(url, str) and url.strip() else None,
            directory if isinstance(directory, str) and directory.strip() else None,
        )
    return None, None


def _pypi_project_urls(info: dict[str, Any]) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = {}
    project_urls = info.get("project_urls")
    if not isinstance(project_urls, dict):
        return buckets
    for key, value in project_urls.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        if not value.strip():
            continue
        buckets.setdefault(_pep753_key(key), []).append(value.strip())
    return buckets


def _pypi_repo_url(info: dict[str, Any]) -> str | None:
    buckets = _pypi_project_urls(info)
    for preferred in PYPI_URL_KEY_PREFERENCE:
        for value in buckets.get(preferred, []):
            if value:
                return value
    home_page = info.get("home_page")
    if isinstance(home_page, str) and home_page.strip():
        return home_page.strip()
    return None


def _pypi_homepage(info: dict[str, Any]) -> str | None:
    buckets = _pypi_project_urls(info)
    for key in ("homepage", "source", "repository"):
        values = buckets.get(key)
        if values:
            return values[0]
    home_page = info.get("home_page")
    if isinstance(home_page, str) and home_page.strip():
        return home_page.strip()
    return None


def _infer_go_repo(module_name: str) -> tuple[str | None, str | None]:
    parts = module_name.strip().split("/")
    if len(parts) >= 3 and parts[0] == "github.com":
        owner = parts[1]
        repo = parts[2].removesuffix(".git")
        if owner and repo:
            return "github.com", owner + "/" + repo
    return None, None


def _select_related_project(
    projects: Any,
) -> tuple[str | None, str | None, str | None]:
    if not isinstance(projects, list):
        return None, None, None
    best: tuple[str, str, str | None] | None = None
    best_score = -1
    for project in projects:
        if not isinstance(project, dict):
            continue
        project_key = project.get("projectKey")
        project_id = project_key.get("id") if isinstance(project_key, dict) else None
        host, full_name = normalize_repo_url(project_id)
        if host is None or full_name is None:
            continue
        relation = project.get("relationType") or ""
        score = 0
        if host == "github.com":
            score += 2
        if relation == "SOURCE_REPO":
            score += 1
        if score > best_score:
            provenance = project.get("relationProvenance") or relation or None
            best = (host, full_name, provenance)
            best_score = score
    return best if best is not None else (None, None, None)


def _homepage_link(links: Any) -> str | None:
    if not isinstance(links, list):
        return None
    for link in links:
        if not isinstance(link, dict):
            continue
        if str(link.get("label", "")).upper() != "HOMEPAGE":
            continue
        url = link.get("url")
        if isinstance(url, str) and url.strip():
            return url.strip()
    return None


def _pick_default_version(package_data: Any) -> str | None:
    versions = package_data.get("versions") if isinstance(package_data, dict) else None
    if not isinstance(versions, list) or not versions:
        return None
    for entry in versions:
        if not isinstance(entry, dict) or not entry.get("isDefault"):
            continue
        version_key = entry.get("versionKey")
        if isinstance(version_key, dict) and version_key.get("version"):
            return str(version_key["version"])
    for entry in reversed(versions):
        if not isinstance(entry, dict):
            continue
        version_key = entry.get("versionKey")
        if isinstance(version_key, dict) and version_key.get("version"):
            return str(version_key["version"])
    return None


def _advisory_ids(advisory_keys: Any) -> list[str]:
    if not isinstance(advisory_keys, list):
        return []
    result: list[str] = []
    for item in advisory_keys:
        if not isinstance(item, dict):
            continue
        identifier = item.get("id")
        if isinstance(identifier, str) and identifier:
            result.append(identifier)
    return result


class PackageMapperClient:
    """Resolve a PackageRef into a PackageMapping."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._client = client
        self._now_fn = now_fn or default_now

    async def resolve(self, pkg: PackageRef) -> PackageMapping:
        fetched_at = self._now_fn()
        deps_data = await self._fetch_deps_dev(pkg)

        repo_host: str | None = None
        repo_full_name: str | None = None
        relation_provenance: str | None = None
        is_deprecated = False
        deprecated_reason: str | None = None
        advisory_ids: list[str] = []
        homepage_url: str | None = None
        source = "deps.dev"
        monorepo_dir: str | None = None
        is_yanked = False
        yanked_reason: str | None = None

        if deps_data is not None:
            repo_host, repo_full_name, relation_provenance = _select_related_project(
                deps_data.get("relatedProjects")
            )
            is_deprecated = bool(deps_data.get("isDeprecated"))
            deprecated_reason = deps_data.get("deprecatedReason") or None
            advisory_ids = _advisory_ids(deps_data.get("advisoryKeys"))
            homepage_url = _homepage_link(deps_data.get("links"))
        else:
            source = pkg.ecosystem

        # Registry fallbacks are conditional: a healthy deps.dev hit already carries the
        # repository identity, so an extra upstream call would only burn quota.
        if pkg.ecosystem == "npm":
            registry = (
                await self._fetch_npm_registry(pkg)
                if repo_host is None or deps_data is None
                else None
            )
            if registry is not None:
                repo_url, directory = _extract_npm_repository(registry.get("repository"))
                if repo_host is None:
                    host, full_name = normalize_repo_url(repo_url)
                    if host is not None and full_name is not None:
                        repo_host, repo_full_name = host, full_name
                if monorepo_dir is None and directory is not None:
                    monorepo_dir = directory
                deprecated = registry.get("deprecated")
                if isinstance(deprecated, str) and deprecated.strip():
                    is_deprecated = True
                    deprecated_reason = deprecated_reason or deprecated.strip()
                if deps_data is None:
                    source = "npm"
        elif pkg.ecosystem == "pypi":
            # PyPI still needs the registry for yanked flags and deprecated package versions.
            registry = (
                await self._fetch_pypi_registry(pkg)
                if repo_host is None or deps_data is None or is_deprecated
                else None
            )
            if registry is not None:
                info = registry.get("info")
                info = info if isinstance(info, dict) else {}
                if repo_host is None:
                    host, full_name = normalize_repo_url(_pypi_repo_url(info))
                    if host is not None and full_name is not None:
                        repo_host, repo_full_name = host, full_name
                if homepage_url is None:
                    homepage_url = _pypi_homepage(info)
                if bool(info.get("yanked")):
                    is_yanked = True
                    reason = info.get("yanked_reason")
                    yanked_reason = (
                        reason.strip() if isinstance(reason, str) and reason.strip() else None
                    )
                if deps_data is None:
                    source = "pypi"
        elif repo_host is None:
            host, full_name = _infer_go_repo(pkg.name)
            if host is not None and full_name is not None:
                repo_host, repo_full_name = host, full_name
                if deps_data is None:
                    source = "go-inference"

        return PackageMapping(
            ecosystem=pkg.ecosystem,
            name=pkg.name,
            version=pkg.version,
            version_key=pkg.version or "",
            repo_host=repo_host,
            repo_full_name=repo_full_name,
            monorepo_dir=monorepo_dir,
            relation_provenance=relation_provenance,
            is_deprecated=is_deprecated,
            deprecated_reason=deprecated_reason,
            is_yanked=is_yanked,
            yanked_reason=yanked_reason,
            advisory_ids=advisory_ids,
            homepage_url=homepage_url,
            source=source,
            fetched_at=fetched_at,
        )

    async def _fetch_deps_dev(self, pkg: PackageRef) -> dict[str, Any] | None:
        system = SYSTEM_BY_ECOSYSTEM.get(pkg.ecosystem)
        if system is None:
            return None
        encoded_name = quote(pkg.name, safe="")
        versions_base = (
            DEPS_DEV_BASE + "/systems/" + system + "/packages/" + encoded_name + "/versions/"
        )
        version = pkg.version
        if version is not None:
            data = await self._get_json(versions_base + quote(version, safe=""))
            if data is not None:
                return data
        # A pinned version can be absent from deps.dev (404) even when the package is
        # known, so fall back to the package's default version before giving up.
        package_data = await self._get_json(
            DEPS_DEV_BASE + "/systems/" + system + "/packages/" + encoded_name
        )
        default_version = _pick_default_version(package_data)
        if default_version is None:
            return None
        return await self._get_json(versions_base + quote(default_version, safe=""))

    async def _fetch_npm_registry(self, pkg: PackageRef) -> dict[str, Any] | None:
        """Fetch one npm version document, falling back to the package's latest release."""
        version = pkg.version or "latest"
        data = await self._get_json(
            NPM_REGISTRY_BASE + "/" + pkg.name + "/" + quote(version, safe="")
        )
        if data is None and pkg.version:
            data = await self._get_json(NPM_REGISTRY_BASE + "/" + pkg.name + "/latest")
        return data

    async def _fetch_pypi_registry(self, pkg: PackageRef) -> dict[str, Any] | None:
        """Fetch one PyPI release document, falling back to the project-level payload."""
        encoded_name = quote(pkg.name, safe="")
        if pkg.version:
            data = await self._get_json(
                PYPI_BASE + "/" + encoded_name + "/" + quote(pkg.version, safe="") + "/json"
            )
            if data is not None:
                return data
        return await self._get_json(PYPI_BASE + "/" + encoded_name + "/json")

    async def _get_json(self, url: str) -> dict[str, Any] | None:
        try:
            response = await self._client.get(url)
        except httpx.HTTPError:
            return None
        if response.status_code != 200:
            return None
        try:
            data = response.json()
        except ValueError:
            return None
        return data if isinstance(data, dict) else None
