"""Zero-network multi-ecosystem dependency manifest detection and parsing.

Every parser here is pure: it reads manifest text and returns canonical
:class:`~deppulse.models.PackageRef` entries. No registry or repository calls are made.
Invalid, unrecognized, or empty manifests raise :class:`ManifestParseError` (a
:class:`ValueError`), which the API layer maps to HTTP 422.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from typing import Any

from deppulse.models import Ecosystem, PackageRef

PACKAGE_JSON = "package.json"
REQUIREMENTS_TXT = "requirements.txt"
PYPROJECT_TOML = "pyproject.toml"
GO_MOD = "go.mod"

MANIFEST_ECOSYSTEMS: dict[str, Ecosystem] = {
    PACKAGE_JSON: "npm",
    REQUIREMENTS_TXT: "pypi",
    PYPROJECT_TOML: "pypi",
    GO_MOD: "go",
}

MANIFEST_TYPES: tuple[str, ...] = (
    PACKAGE_JSON,
    REQUIREMENTS_TXT,
    PYPROJECT_TOML,
    GO_MOD,
)

_TYPE_ALIASES: dict[str, str] = {
    "package.json": PACKAGE_JSON,
    "package-json": PACKAGE_JSON,
    "packagejson": PACKAGE_JSON,
    "npm": PACKAGE_JSON,
    "requirements.txt": REQUIREMENTS_TXT,
    "requirements": REQUIREMENTS_TXT,
    "requirement": REQUIREMENTS_TXT,
    "requirements.in": REQUIREMENTS_TXT,
    "pip": REQUIREMENTS_TXT,
    "pyproject.toml": PYPROJECT_TOML,
    "pyproject": PYPROJECT_TOML,
    "poetry": PYPROJECT_TOML,
    "go.mod": GO_MOD,
    "gomod": GO_MOD,
    "go": GO_MOD,
}

_REQUIREMENT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*")
_REQUIREMENT_OP_RE = re.compile(r"^(===|==|>=|<=|~=|!=|>|<)\s*(.+)$")
_VERSION_RE = re.compile(r"^(\d+(?:\.\d+){0,3}(?:[-+][0-9A-Za-z.\-]+)?)$")
_CONSTRAINT_VERSION_RE = re.compile(
    r"^(?:\^|~=|~|>=|=|>)?\s*v?(\d+(?:\.\d+){0,3}(?:[-+][0-9A-Za-z.\-]+)?)"
)
_GO_REQUIRE_RE = re.compile(r"(?m)^\s*require\b")
_GO_MODULE_RE = re.compile(r"(?m)^\s*module\s+\S+")
_INLINE_COMMENT_RE = re.compile(r"\s+#.*$")

_UNRESOLVABLE_PREFIXES: tuple[str, ...] = (
    "workspace:",
    "file:",
    "link:",
    "portal:",
    "patch:",
    "catalog:",
    "git+",
    "git:",
    "github:",
    "gitlab:",
    "bitbucket:",
    "http:",
    "https:",
    "npm:",
    "../",
    "./",
    "/",
)

_FLOATING_SPECS = frozenset({"*", "latest", "next", "x", "any"})


class ManifestParseError(ValueError):
    """Raised when manifest content is invalid, unrecognized, or declares no packages."""


@dataclass(frozen=True, slots=True)
class ManifestParseResult:
    """Detected manifest type, its ecosystem, and the deduplicated packages it declares."""

    manifest_type: str
    ecosystem: Ecosystem
    packages: list[PackageRef]


# ---------------------------------------------------------------------------
# Type detection
# ---------------------------------------------------------------------------


def _resolve_filename_type(filename: str) -> str | None:
    name = filename.strip().replace("\\", "/").rsplit("/", 1)[-1].lower()
    if name in _TYPE_ALIASES:
        return _TYPE_ALIASES[name]
    if name.endswith(".txt") and "requirement" in name:
        return REQUIREMENTS_TXT
    if name.endswith(".in") and "requirement" in name:
        return REQUIREMENTS_TXT
    return None


def detect_manifest_type(content: str, filename: str | None = None) -> str:
    """Detect the manifest type, preferring a recognized filename over content sniffing."""
    if filename:
        resolved = _resolve_filename_type(filename)
        if resolved is not None:
            return resolved

    if not isinstance(content, str):
        raise ManifestParseError("Manifest content must be a string.")
    stripped = content.strip()
    if not stripped:
        raise ManifestParseError("Manifest content is empty.")

    if "[project]" in stripped or "[tool.poetry" in stripped:
        return PYPROJECT_TOML
    if stripped[0] in "{[":
        return PACKAGE_JSON
    if _GO_MODULE_RE.search(stripped) or _GO_REQUIRE_RE.search(stripped):
        return GO_MOD
    if _looks_like_requirements(stripped):
        return REQUIREMENTS_TXT

    raise ManifestParseError(
        "Unrecognized manifest content: expected package.json, requirements.txt, "
        "pyproject.toml, or go.mod."
    )


def _logical_requirement_lines(content: str) -> list[str]:
    logical: list[str] = []
    buffer = ""
    for raw_line in content.splitlines():
        line = raw_line.rstrip()
        if line.endswith("\\"):
            buffer += line[:-1] + " "
            continue
        buffer += line
        if buffer.strip():
            logical.append(buffer)
        buffer = ""
    if buffer.strip():
        logical.append(buffer)
    return logical


def _looks_like_requirements(content: str) -> bool:
    for raw_line in _logical_requirement_lines(content):
        line = _INLINE_COMMENT_RE.sub("", raw_line).strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        if _parse_requirement_spec(line) is not None:
            return True
    return False


# ---------------------------------------------------------------------------
# Version constraint helpers
# ---------------------------------------------------------------------------


def _clean_version(candidate: str) -> str | None:
    value = candidate.strip()
    if not value or "," in value or "*" in value:
        return None
    match = _VERSION_RE.match(value)
    return match.group(1) if match else None


def _extract_constraint_version(spec: str | None) -> str | None:
    """Extract a concrete pinned/lower-bound version from an ecosystem specifier.

    Only unambiguous single-constraint specifiers resolve; ranges such as
    ">=1.2.3 <2.0.0", unions such as "^1.0.0 || ^2.0.0", and unresolvable
    local/git specifiers all yield None while the caller keeps raw_spec.
    """
    if not spec:
        return None
    value = spec.strip()
    if not value:
        return None
    lowered = value.lower()
    if lowered in _FLOATING_SPECS:
        return None
    if lowered.startswith(_UNRESOLVABLE_PREFIXES):
        return None
    if "||" in value or " - " in value or "," in value:
        return None
    if value.startswith("!="):
        return None
    if value.startswith("<") or (value.startswith(">") and not value.startswith(">=")):
        return None
    match = _CONSTRAINT_VERSION_RE.match(value)
    if match is None:
        return None
    if value[match.end() :].strip():
        # A second comparator remains (e.g. ">=1.2.3 <2"): the bound is ambiguous.
        return None
    return _clean_version(match.group(1))


def _canonicalize_name(name: str, ecosystem: Ecosystem) -> str:
    """Normalize a package name per ecosystem conventions.

    PyPI follows PEP 503; npm names are lowercase by registry rule. Go module
    paths are case-sensitive and therefore preserved verbatim.
    """
    cleaned = name.strip()
    if ecosystem == "pypi":
        return re.sub(r"[-_.]+", "-", cleaned).lower()
    if ecosystem == "npm":
        return cleaned.lower()
    return cleaned


def _parse_requirement_spec(spec: str) -> tuple[str, str | None, str | None] | None:
    """Parse one PEP 508 requirement string into (raw name, version, raw spec)."""
    raw = spec.strip()
    if not raw:
        return None
    core = raw.split(";", 1)[0].strip()
    raw_declaration = core or raw
    if not core:
        return None
    match = _REQUIREMENT_NAME_RE.match(core)
    if not match:
        return None
    name = match.group(0)
    rest = core[match.end() :].strip()

    if rest.startswith("["):
        closing = rest.find("]")
        if closing == -1:
            return None
        rest = rest[closing + 1 :].strip()

    if rest.startswith("@"):
        return name, None, raw_declaration
    if not rest:
        return name, None, raw_declaration

    op_match = _REQUIREMENT_OP_RE.match(rest)
    if not op_match:
        return None
    operator, version_text = op_match.group(1), op_match.group(2)
    version = _clean_version(version_text) if operator in {"==", "===", ">=", "~="} else None
    return name, version, raw_declaration


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------


def _merge_scopes(existing: str | None, incoming: str | None) -> str | None:
    scopes: list[str] = []
    for value in (existing, incoming):
        if not value:
            continue
        for part in value.split(","):
            scope = part.strip()
            if scope and scope not in scopes:
                scopes.append(scope)
    return ",".join(scopes) or None


def _deduplicate(packages: list[PackageRef]) -> list[PackageRef]:
    merged: dict[tuple[str, str], PackageRef] = {}
    order: list[tuple[str, str]] = []
    for package in packages:
        key = (package.ecosystem, package.name)
        existing = merged.get(key)
        if existing is None:
            merged[key] = package
            order.append(key)
            continue
        merged[key] = existing.model_copy(
            update={
                "version": existing.version or package.version,
                "raw_spec": existing.raw_spec or package.raw_spec,
                "scope": _merge_scopes(existing.scope, package.scope),
            }
        )
    return [merged[key] for key in order]


# ---------------------------------------------------------------------------
# package.json
# ---------------------------------------------------------------------------


def _parse_package_json(content: str) -> list[PackageRef]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ManifestParseError(f"Invalid package.json: {exc.msg}.") from exc

    if not isinstance(data, dict):
        raise ManifestParseError("Invalid package.json: top-level value must be an object.")

    packages: list[PackageRef] = []
    for field, scope in (("dependencies", "prod"), ("devDependencies", "dev")):
        block = data.get(field)
        if block is None:
            continue
        if not isinstance(block, dict):
            raise ManifestParseError(f"Invalid package.json: '{field}' must be an object.")
        for raw_name, raw_spec in block.items():
            name = raw_name.strip()
            if not name:
                raise ManifestParseError("Invalid package.json: empty dependency name.")
            if raw_spec is not None and not isinstance(raw_spec, str):
                raise ManifestParseError(
                    f"Invalid package.json: spec for '{name}' must be a string or null."
                )
            spec = raw_spec.strip() if isinstance(raw_spec, str) else None
            if isinstance(raw_spec, str) and not spec:
                raise ManifestParseError(f"Invalid package.json: empty spec for '{name}'.")
            packages.append(
                PackageRef(
                    ecosystem="npm",
                    name=_canonicalize_name(name, "npm"),
                    version=_extract_constraint_version(spec),
                    scope=scope,
                    raw_spec=spec,
                )
            )

    if not packages:
        raise ManifestParseError("package.json declares no dependencies or devDependencies.")
    return packages


# ---------------------------------------------------------------------------
# requirements.txt
# ---------------------------------------------------------------------------


def _parse_requirements_txt(content: str) -> list[PackageRef]:
    packages: list[PackageRef] = []
    for raw_line in _logical_requirement_lines(content):
        line = _INLINE_COMMENT_RE.sub("", raw_line).strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        parsed = _parse_requirement_spec(line)
        if parsed is None:
            raise ManifestParseError(f"Unrecognized requirement line: {line!r}.")
        raw_name, version, raw_spec = parsed
        packages.append(
            PackageRef(
                ecosystem="pypi",
                name=_canonicalize_name(raw_name, "pypi"),
                version=version,
                scope="prod",
                raw_spec=raw_spec,
            )
        )

    if not packages:
        raise ManifestParseError("requirements.txt declares no requirements.")
    return packages


# ---------------------------------------------------------------------------
# pyproject.toml
# ---------------------------------------------------------------------------


def _poetry_version(value: Any) -> str | None:
    if isinstance(value, str):
        return _extract_constraint_version(value)
    if isinstance(value, dict):
        version = value.get("version")
        return _extract_constraint_version(version) if isinstance(version, str) else None
    return None


def _parse_pyproject_toml(content: str) -> list[PackageRef]:
    try:
        data = tomllib.loads(content)
    except tomllib.TOMLDecodeError as exc:
        raise ManifestParseError(f"Invalid pyproject.toml: {exc}.") from exc

    if not isinstance(data, dict) or not data:
        raise ManifestParseError("pyproject.toml is empty.")

    packages: list[PackageRef] = []
    project = data.get("project")
    if isinstance(project, dict):
        packages.extend(_parse_pep621_project(project))

    poetry = data.get("tool", {})
    poetry_section = poetry.get("poetry") if isinstance(poetry, dict) else None
    if isinstance(poetry_section, dict):
        packages.extend(_parse_poetry_section(poetry_section))

    if not packages:
        raise ManifestParseError(
            "pyproject.toml declares no [project.dependencies] or [tool.poetry.dependencies]."
        )
    return packages


def _parse_pep621_project(project: dict[str, Any]) -> list[PackageRef]:
    packages: list[PackageRef] = []

    dependencies = project.get("dependencies", [])
    if not isinstance(dependencies, list):
        raise ManifestParseError("Invalid pyproject.toml: 'project.dependencies' must be a list.")
    for entry in dependencies:
        packages.append(_pep508_package(entry, scope="prod"))

    optional = project.get("optional-dependencies")
    if optional is None:
        return packages
    if not isinstance(optional, dict):
        raise ManifestParseError(
            "Invalid pyproject.toml: 'project.optional-dependencies' must be a table."
        )
    for group, entries in optional.items():
        if not isinstance(entries, list):
            raise ManifestParseError(
                f"Invalid pyproject.toml: optional group '{group}' must be a list."
            )
        for entry in entries:
            packages.append(_pep508_package(entry, scope=f"optional:{group}"))
    return packages


def _pep508_package(entry: Any, scope: str) -> PackageRef:
    if not isinstance(entry, str):
        raise ManifestParseError("Invalid pyproject.toml: dependency entries must be strings.")
    parsed = _parse_requirement_spec(entry)
    if parsed is None:
        raise ManifestParseError(f"Invalid PEP 508 requirement: {entry!r}.")
    raw_name, version, raw_spec = parsed
    return PackageRef(
        ecosystem="pypi",
        name=_canonicalize_name(raw_name, "pypi"),
        version=version,
        scope=scope,
        raw_spec=raw_spec,
    )


def _parse_poetry_section(poetry: dict[str, Any]) -> list[PackageRef]:
    packages: list[PackageRef] = []
    packages.extend(_poetry_dependencies(poetry.get("dependencies"), scope="prod"))

    groups = poetry.get("group")
    if isinstance(groups, dict):
        for group_name, group in groups.items():
            if not isinstance(group, dict):
                continue
            packages.extend(
                _poetry_dependencies(group.get("dependencies"), scope=f"group:{group_name}")
            )
    return packages


def _poetry_dependencies(block: Any, scope: str) -> list[PackageRef]:
    if block is None:
        return []
    if not isinstance(block, dict):
        raise ManifestParseError("Invalid pyproject.toml: Poetry dependencies must be a table.")
    packages: list[PackageRef] = []
    for raw_name, spec in block.items():
        if raw_name.strip().lower() == "python":
            continue
        packages.append(
            PackageRef(
                ecosystem="pypi",
                name=_canonicalize_name(raw_name, "pypi"),
                version=_poetry_version(spec),
                scope=scope,
                raw_spec=spec if isinstance(spec, str) else None,
            )
        )
    return packages


# ---------------------------------------------------------------------------
# go.mod
# ---------------------------------------------------------------------------


def _go_package(name: str, version: str | None, indirect: bool) -> PackageRef:
    return PackageRef(
        ecosystem="go",
        name=_canonicalize_name(name, "go"),
        version=version,
        scope="indirect" if indirect else "direct",
        raw_spec=version,
    )


def _parse_go_mod(content: str) -> list[PackageRef]:
    packages: list[PackageRef] = []
    in_block = False

    for raw_line in content.splitlines():
        indirect = "// indirect" in raw_line
        line = raw_line.split("//", 1)[0].strip()
        if not line:
            continue

        if in_block:
            if line.startswith(")"):
                in_block = False
                continue
            parts = line.split()
            if len(parts) >= 2:
                packages.append(_go_package(parts[0], parts[1], indirect))
            continue

        if not line.startswith("require"):
            continue
        rest = line[len("require") :].strip()
        if not rest:
            continue
        if rest.startswith("("):
            remainder = rest[1:].strip()
            if remainder.startswith(")"):
                continue
            in_block = True
            if remainder:
                parts = remainder.rstrip(")").split()
                if len(parts) >= 2:
                    packages.append(_go_package(parts[0], parts[1], indirect))
            continue
        parts = rest.split()
        if len(parts) >= 2:
            packages.append(_go_package(parts[0], parts[1], indirect))

    if not packages:
        raise ManifestParseError("go.mod declares no require directives.")
    return packages


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------


def _normalize_manifest_type(manifest_type: str) -> str:
    resolved = _TYPE_ALIASES.get(manifest_type.strip().lower())
    if resolved is None:
        raise ManifestParseError(
            f"Unsupported manifest type {manifest_type!r}; expected one of "
            f"{', '.join(MANIFEST_TYPES)}."
        )
    return resolved


def parse_manifest_result(
    content: str,
    manifest_type: str | None = None,
    filename: str | None = None,
) -> ManifestParseResult:
    """Parse manifest content into a typed result with deduplicated packages."""
    if not isinstance(content, str):
        raise ManifestParseError("Manifest content must be a string.")

    resolved_type = (
        _normalize_manifest_type(manifest_type)
        if manifest_type is not None
        else detect_manifest_type(content, filename)
    )
    parsers = {
        PACKAGE_JSON: _parse_package_json,
        REQUIREMENTS_TXT: _parse_requirements_txt,
        PYPROJECT_TOML: _parse_pyproject_toml,
        GO_MOD: _parse_go_mod,
    }
    packages = _deduplicate(parsers[resolved_type](content))
    return ManifestParseResult(
        manifest_type=resolved_type,
        ecosystem=MANIFEST_ECOSYSTEMS[resolved_type],
        packages=packages,
    )


def parse_manifest(
    content: str,
    manifest_type: str | None = None,
    filename: str | None = None,
) -> list[PackageRef]:
    """Parse manifest content into a deduplicated list of canonical PackageRef entries."""
    result = parse_manifest_result(content, manifest_type=manifest_type, filename=filename)
    return list(result.packages)
