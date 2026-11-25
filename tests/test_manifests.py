"""Behavior tests for multi-ecosystem manifest detection and parsing."""

import pytest

from deppulse.manifests import (
    ManifestParseError,
    ManifestParseResult,
    detect_manifest_type,
    parse_manifest,
    parse_manifest_result,
)
from deppulse.models import PackageRef

# ---------------------------------------------------------------------------
# Manifest type detection
# ---------------------------------------------------------------------------


def test_detect_manifest_type_from_filename_wins_over_content() -> None:
    assert detect_manifest_type("{}", filename="package.json") == "package.json"
    assert detect_manifest_type("flask==3.0.0", filename="requirements.txt") == "requirements.txt"
    assert detect_manifest_type("", filename="pyproject.toml") == "pyproject.toml"
    assert detect_manifest_type("nonsense", filename="go.mod") == "go.mod"
    assert detect_manifest_type("flask==3.0.0", filename="requirements-dev.txt") == (
        "requirements.txt"
    )
    assert detect_manifest_type("flask==3.0.0", filename="REQUIREMENTS.txt") == (
        "requirements.txt"
    )


def test_detect_manifest_type_from_content_when_filename_absent() -> None:
    package_json = '{"name": "app", "dependencies": {"react": "^18.2.0"}}'
    assert detect_manifest_type(package_json) == "package.json"

    pyproject = """[project]
name = "demo"
dependencies = ["httpx>=0.28.0"]
"""
    assert detect_manifest_type(pyproject) == "pyproject.toml"

    poetry = """[tool.poetry]
name = "demo"
[tool.poetry.dependencies]
python = "^3.12"
"""
    assert detect_manifest_type(poetry) == "pyproject.toml"

    go_mod = """module example.com/demo

go 1.22

require github.com/gin-gonic/gin v1.9.1
"""
    assert detect_manifest_type(go_mod) == "go.mod"

    requirements = """# prod deps
requests==2.32.0
"""
    assert detect_manifest_type(requirements) == "requirements.txt"


def test_detect_manifest_type_rejects_empty_or_unrecognized_input() -> None:
    for bad in ["", "   \n\t  "]:
        with pytest.raises(ManifestParseError):
            detect_manifest_type(bad)


def test_detect_manifest_type_rejects_unknown_filename_with_unrecognized_content() -> None:
    with pytest.raises(ManifestParseError):
        detect_manifest_type("\x00\x01binary goo", filename="deps.xyz")


def test_manifest_parse_error_is_value_error() -> None:
    assert issubclass(ManifestParseError, ValueError)
    with pytest.raises(ValueError):
        parse_manifest("", manifest_type="requirements.txt")


# ---------------------------------------------------------------------------
# package.json
# ---------------------------------------------------------------------------


def test_parse_package_json_reads_prod_and_dev_scopes_with_semver_extraction() -> None:
    content = """
    {
      "name": "demo",
      "dependencies": {
        "react": "^18.2.0",
        "lodash": "~4.17.21",
        "express": ">=4.18.2",
        "left-pad": "1.3.0",
        "floating": "*",
        "tracking": "latest"
      },
      "devDependencies": {
        "typescript": "^5.4.0",
        "vitest": "1.6.0"
      }
    }
    """
    packages = parse_manifest(content, filename="package.json")

    by_name = {p.name: p for p in packages}
    assert [p.name for p in packages] == [
        "react",
        "lodash",
        "express",
        "left-pad",
        "floating",
        "tracking",
        "typescript",
        "vitest",
    ]
    assert by_name["react"].version == "18.2.0"
    assert by_name["react"].raw_spec == "^18.2.0"
    assert by_name["react"].scope == "prod"
    assert by_name["react"].ecosystem == "npm"
    assert by_name["lodash"].version == "4.17.21"
    assert by_name["express"].version == "4.18.2"
    assert by_name["left-pad"].version == "1.3.0"
    assert by_name["floating"].version is None
    assert by_name["floating"].raw_spec == "*"
    assert by_name["tracking"].version is None
    assert by_name["tracking"].raw_spec == "latest"
    assert by_name["typescript"].scope == "dev"
    assert by_name["typescript"].version == "5.4.0"
    assert by_name["vitest"].scope == "dev"


def test_parse_package_json_keeps_unresolvable_local_specifiers_without_version() -> None:
    content = """
    {
      "dependencies": {
        "workspace-pkg": "workspace:*",
        "local-pkg": "file:../local-pkg",
        "linked-pkg": "link:../linked-pkg",
        "git-pkg": "git+https://github.com/org/git-pkg.git#v1.2.3"
      }
    }
    """
    packages = parse_manifest(content, manifest_type="package.json")

    assert [p.name for p in packages] == ["workspace-pkg", "local-pkg", "linked-pkg", "git-pkg"]
    assert all(p.version is None for p in packages)
    assert {p.raw_spec for p in packages} == {
        "workspace:*",
        "file:../local-pkg",
        "link:../linked-pkg",
        "git+https://github.com/org/git-pkg.git#v1.2.3",
    }
    assert {p.scope for p in packages} == {"prod"}


def test_parse_package_json_leaves_ambiguous_ranges_unpinned() -> None:
    content = """
    {
      "dependencies": {
        "range-pkg": ">=1.2.3 <2.0.0",
        "union-pkg": "^1.0.0 || ^2.0.0",
        "hyphen-pkg": "1.2.3 - 2.3.4",
        "lt-pkg": "<2.0.0",
        "gt-pkg": ">1.2.3",
        "not-pkg": "!=1.2.3"
      }
    }
    """
    packages = parse_manifest(content, manifest_type="package.json")

    assert [p.name for p in packages] == [
        "range-pkg",
        "union-pkg",
        "hyphen-pkg",
        "lt-pkg",
        "gt-pkg",
        "not-pkg",
    ]
    assert all(p.version is None for p in packages)
    assert {p.raw_spec for p in packages} == {
        ">=1.2.3 <2.0.0",
        "^1.0.0 || ^2.0.0",
        "1.2.3 - 2.3.4",
        "<2.0.0",
        ">1.2.3",
        "!=1.2.3",
    }


def test_parse_package_json_dedupes_package_listed_in_both_scopes() -> None:
    content = """
    {
      "dependencies": {"react": "^18.2.0", "@types/react": null},
      "devDependencies": {"react": "^17.0.0"}
    }
    """
    packages = parse_manifest(content, manifest_type="package.json")

    assert [p.name for p in packages] == ["react", "@types/react"]
    react = packages[0]
    assert react.version == "18.2.0"
    assert react.scope == "prod,dev"


def test_parse_package_json_rejects_invalid_or_empty_manifests() -> None:
    invalid_cases = [
        "{not json",
        "[]",
        '"just a string"',
        "{}",
        '{"name": "nothing-here"}',
        '{"dependencies": {}}',
        '{"dependencies": {"react": "   "}}',
    ]
    for content in invalid_cases:
        with pytest.raises(ManifestParseError):
            parse_manifest(content, manifest_type="package.json")


# ---------------------------------------------------------------------------
# requirements.txt
# ---------------------------------------------------------------------------


def test_parse_requirements_ignores_flags_comments_and_blank_lines() -> None:
    content = """
# production dependencies

-r base.txt
--requirement other.txt
-c constraints.txt
-e .
--editable ../local
--index-url https://pypi.org/simple
-i https://mirror.example.com/simple
--extra-index-url https://extra.example.com/simple
--trusted-host pypi.org
--find-links ./wheels
--no-binary :all:
--hash=sha256:deadbeef
requests==2.32.0
"""
    packages = parse_manifest(content, filename="requirements.txt")

    assert [(p.name, p.version) for p in packages] == [("requests", "2.32.0")]
    assert packages[0].ecosystem == "pypi"
    assert packages[0].scope == "prod"


def test_parse_requirements_strips_inline_comments_extras_and_environment_markers() -> None:
    content = """
requests[socks]==2.32.0  # http client
httpx>=0.28.0 ; python_version >= "3.12"
click~=8.1.7;python_version<'3.13'
numpy==1.26.4 # pinned
urllib3!=2.0.0
"""
    packages = parse_manifest(content, manifest_type="requirements.txt")

    by_name = {p.name: p for p in packages}
    assert list(by_name) == ["requests", "httpx", "click", "numpy", "urllib3"]

    assert by_name["requests"].version == "2.32.0"
    assert by_name["requests"].raw_spec == "requests[socks]==2.32.0"

    assert by_name["httpx"].version == "0.28.0"
    assert by_name["httpx"].raw_spec == "httpx>=0.28.0"

    assert by_name["click"].version == "8.1.7"
    assert by_name["numpy"].version == "1.26.4"
    assert by_name["urllib3"].version is None


def test_parse_requirements_normalizes_pep503_names_and_dedupes() -> None:
    content = """
Requests==2.32.0
requests[socks]==2.32.0
zope.interface==6.1
zope-interface>=6.0
not-safe==1.0
"""
    packages = parse_manifest(content, manifest_type="requirements.txt")

    assert [p.name for p in packages] == [
        "requests",
        "zope-interface",
        "not-safe",
    ]
    assert packages[0].version == "2.32.0"
    assert packages[0].scope == "prod"
    assert packages[1].version == "6.1"


def test_parse_requirements_supports_line_continuations_and_direct_urls() -> None:
    content = """
package @ https://example.com/package-1.0.0.tar.gz
flask \
    ==3.0.0
"""
    packages = parse_manifest(content, manifest_type="requirements.txt")

    assert [(p.name, p.version) for p in packages] == [
        ("package", None),
        ("flask", "3.0.0"),
    ]


def test_parse_requirements_rejects_empty_or_unsupported_only_manifests() -> None:
    for content in [
        "",
        "   \n\n",
        "# only comments\n\n",
        "-r base.txt\n-c constraints.txt\n--index-url https://pypi.org/simple\n",
    ]:
        with pytest.raises(ManifestParseError):
            parse_manifest(content, manifest_type="requirements.txt")


# ---------------------------------------------------------------------------
# pyproject.toml
# ---------------------------------------------------------------------------


def test_parse_pyproject_pep621_dependencies_and_optional_groups() -> None:
    content = """
[project]
name = "demo"
dependencies = [
    "fastapi>=0.115.0",
    "httpx~=0.28.0 ; python_version >= '3.12'",
]

[project.optional-dependencies]
dev = ["pytest>=8.0.0"]
docs = ["mkdocs-material==9.5.0"]
"""
    packages = parse_manifest(content, filename="pyproject.toml")

    by_name = {p.name: p for p in packages}
    assert list(by_name) == ["fastapi", "httpx", "pytest", "mkdocs-material"]
    assert by_name["fastapi"].scope == "prod"
    assert by_name["fastapi"].version == "0.115.0"
    assert by_name["httpx"].version == "0.28.0"
    assert by_name["pytest"].scope == "optional:dev"
    assert by_name["pytest"].version == "8.0.0"
    assert by_name["mkdocs-material"].scope == "optional:docs"
    assert by_name["mkdocs-material"].version == "9.5.0"
    assert all(p.ecosystem == "pypi" for p in packages)


def test_parse_pyproject_poetry_dependencies_skips_python_runtime() -> None:
    content = """
[tool.poetry]
name = "demo"

[tool.poetry.dependencies]
python = "^3.12"
requests = "^2.32.0"
httpx = { version = ">=0.28.0", optional = true }
local-lib = { path = "../local-lib" }

[tool.poetry.group.dev.dependencies]
pytest = "^8.0.0"

[tool.poetry.group.lint.dependencies]
ruff = "0.8.0"
"""
    packages = parse_manifest(content, manifest_type="pyproject.toml")

    by_name = {p.name: p for p in packages}
    assert "python" not in by_name
    assert list(by_name) == ["requests", "httpx", "local-lib", "pytest", "ruff"]
    assert by_name["requests"].scope == "prod"
    assert by_name["requests"].version == "2.32.0"
    assert by_name["httpx"].version == "0.28.0"
    assert by_name["local-lib"].version is None
    assert by_name["pytest"].scope == "group:dev"
    assert by_name["pytest"].version == "8.0.0"
    assert by_name["ruff"].scope == "group:lint"
    assert by_name["ruff"].version == "0.8.0"


def test_parse_pyproject_reuses_pep508_parsing_for_requirements_like_strings() -> None:
    content = """
[project]
name = "demo"
dependencies = ["Django[argon2]>=5.0.0 ; python_version >= '3.12'"]
"""
    packages = parse_manifest(content, manifest_type="pyproject.toml")

    assert len(packages) == 1
    assert packages[0].name == "django"
    assert packages[0].version == "5.0.0"
    assert packages[0].raw_spec == "Django[argon2]>=5.0.0"


def test_parse_pyproject_rejects_invalid_toml_or_missing_dependency_tables() -> None:
    for content in [
        "",
        "[project",
        "[project]\nname = 'demo'",
        "[tool.poetry]\nname = 'demo'",
        "[project]\ndependencies = []",
    ]:
        with pytest.raises(ManifestParseError):
            parse_manifest(content, manifest_type="pyproject.toml")


# ---------------------------------------------------------------------------
# go.mod
# ---------------------------------------------------------------------------


def test_parse_go_mod_single_line_and_block_requires() -> None:
    content = """
module example.com/demo

go 1.22

require github.com/gin-gonic/gin v1.9.1

require (
    github.com/stretchr/testify v1.9.0
    golang.org/x/sync v0.7.0 // indirect
    github.com/gogo/protobuf v1.3.2
)

replace github.com/old/pkg => github.com/new/pkg v1.0.0

exclude github.com/bad/pkg v0.1.0
"""
    packages = parse_manifest(content, filename="go.mod")

    by_name = {p.name: p for p in packages}
    assert list(by_name) == [
        "github.com/gin-gonic/gin",
        "github.com/stretchr/testify",
        "golang.org/x/sync",
        "github.com/gogo/protobuf",
    ]
    assert by_name["github.com/gin-gonic/gin"].version == "v1.9.1"
    assert by_name["github.com/gin-gonic/gin"].scope == "direct"
    assert by_name["github.com/stretchr/testify"].scope == "direct"
    assert by_name["golang.org/x/sync"].scope == "indirect"
    assert by_name["github.com/gogo/protobuf"].scope == "direct"
    assert all(p.ecosystem == "go" for p in packages)
    assert "github.com/old/pkg" not in by_name
    assert "github.com/bad/pkg" not in by_name


def test_parse_go_mod_preserves_case_sensitive_module_paths() -> None:
    content = """
module example.com/demo

require github.com/Sirupsen/logrus v1.9.3
"""
    packages = parse_manifest(content, manifest_type="go.mod")

    assert [p.name for p in packages] == ["github.com/Sirupsen/logrus"]


def test_parse_go_mod_dedupes_and_merges_scopes_deterministically() -> None:
    content = """
module example.com/demo

require github.com/pkg/errors v0.9.1 // indirect

require (
    github.com/pkg/errors v0.9.1
    github.com/gin-gonic/gin v1.9.1 // indirect
)
"""
    packages = parse_manifest(content, manifest_type="go.mod")

    assert [p.name for p in packages] == [
        "github.com/pkg/errors",
        "github.com/gin-gonic/gin",
    ]
    assert packages[0].scope == "indirect,direct"
    assert packages[1].scope == "indirect"


def test_parse_go_mod_rejects_manifests_without_require_directives() -> None:
    for content in [
        "",
        "module example.com/demo\n\ngo 1.22\n",
        "// just comments\n",
    ]:
        with pytest.raises(ManifestParseError):
            parse_manifest(content, manifest_type="go.mod")


# ---------------------------------------------------------------------------
# Aggregate helpers and cross-cutting guarantees
# ---------------------------------------------------------------------------


def test_parse_manifest_result_reports_type_ecosystem_and_packages() -> None:
    content = '{"dependencies": {"react": "^18.2.0"}}'
    result = parse_manifest_result(content, filename="package.json")

    assert isinstance(result, ManifestParseResult)
    assert result.manifest_type == "package.json"
    assert result.ecosystem == "npm"
    assert result.packages == [
        PackageRef(
            ecosystem="npm",
            name="react",
            version="18.2.0",
            scope="prod",
            raw_spec="^18.2.0",
        )
    ]


def test_parse_manifest_infers_type_from_filename_and_content() -> None:
    from_name = parse_manifest('{"dependencies": {"vue": "3.4.0"}}', filename="package.json")
    from_content = parse_manifest('{"dependencies": {"vue": "3.4.0"}}')

    assert from_name == from_content
    assert [p.name for p in from_name] == ["vue"]


def test_parse_manifest_rejects_unknown_manifest_type() -> None:
    with pytest.raises(ManifestParseError):
        parse_manifest("{}", manifest_type="cargo.toml")


def test_parse_manifest_accepts_friendly_type_aliases() -> None:
    packages = parse_manifest("requests==2.32.0", manifest_type="requirements")
    assert [(p.name, p.version) for p in packages] == [("requests", "2.32.0")]


def test_parse_manifest_returns_fresh_lists_and_package_refs() -> None:
    content = '{"dependencies": {"react": "^18.2.0"}}'
    first = parse_manifest(content, manifest_type="package.json")
    first.clear()

    second = parse_manifest(content, manifest_type="package.json")
    assert [p.name for p in second] == ["react"]
