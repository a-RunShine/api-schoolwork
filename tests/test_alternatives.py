"""Behavior tests for the curated built-in Alternatives catalog."""

import pytest

from deppulse.alternatives import (
    CATALOG,
    catalog_packages,
    normalize_lookup_name,
    suggest_alternatives,
)
from deppulse.models import AlternativeCandidate

UNMAPPED_NOTE = "暂无内置替代映射，可使用横向对比台手动输入候选包对比真实指标。"


def test_catalog_covers_npm_pypi_and_go_with_at_least_35_real_entries() -> None:
    assert set(CATALOG) == {"npm", "pypi", "go"}
    total = sum(len(entries) for entries in CATALOG.values())
    assert total >= 35
    assert len(CATALOG["npm"]) >= 10
    assert len(CATALOG["pypi"]) >= 8
    assert len(CATALOG["go"]) >= 8


def test_catalog_packages_are_sorted_and_deduplicated_across_ecosystems() -> None:
    packages = catalog_packages()
    assert len(packages) == sum(len(entries) for entries in CATALOG.values())
    assert len(set(packages)) == len(packages)
    assert packages == sorted(packages)
    assert ("npm", "request") in packages
    assert ("pypi", "pypdf2") in packages
    assert ("go", "github.com/gogo/protobuf") in packages


def test_every_catalog_entry_suggests_distinct_real_candidates_with_reasons() -> None:
    for ecosystem, entries in CATALOG.items():
        for source, candidates in entries.items():
            assert candidates, f"{ecosystem}:{source} must have at least one alternative"
            names = [candidate.name for candidate in candidates]
            assert len(names) == len(set(names))
            assert source not in names, f"{ecosystem}:{source} cannot suggest itself"
            for candidate in candidates:
                assert isinstance(candidate, AlternativeCandidate)
                assert candidate.ecosystem == ecosystem
                assert candidate.name.strip() == candidate.name
                assert candidate.name
                assert candidate.reason.strip()


@pytest.mark.parametrize(
    ("ecosystem", "source", "expected_names"),
    [
        ("npm", "request", {"undici", "got"}),
        ("npm", "moment", {"dayjs", "date-fns"}),
        ("npm", "tslint", {"eslint", "typescript-eslint"}),
        ("npm", "node-uuid", {"uuid"}),
        ("npm", "node-sass", {"sass", "sass-embedded"}),
        ("npm", "querystring", {"qs"}),
        ("pypi", "pypdf2", {"pypdf"}),
        ("pypi", "nose", {"pytest"}),
        ("pypi", "pycrypto", {"cryptography", "pycryptodome"}),
        ("pypi", "boto", {"boto3"}),
        ("pypi", "chardet", {"charset-normalizer"}),
        ("go", "github.com/gogo/protobuf", {"google.golang.org/protobuf"}),
        ("go", "github.com/golang/lint", {"honnef.co/go/tools"}),
        ("go", "github.com/dgrijalva/jwt-go", {"github.com/golang-jwt/jwt/v5"}),
    ],
)
def test_known_high_risk_packages_map_to_expected_replacements(
    ecosystem: str, source: str, expected_names: set[str]
) -> None:
    candidates, note = suggest_alternatives(ecosystem, source)  # type: ignore[arg-type]

    assert note is None
    assert {candidate.name for candidate in candidates} == expected_names
    assert all(candidate.ecosystem == ecosystem for candidate in candidates)


def test_suggest_alternatives_returns_catalog_candidates_verbatim() -> None:
    candidates, note = suggest_alternatives("npm", "moment")

    assert note is None
    assert candidates == list(CATALOG["npm"]["moment"])
    assert candidates[0].reason


@pytest.mark.parametrize(
    ("ecosystem", "source"),
    [
        ("npm", "React"),
        ("npm", "  moment  "),
        ("pypi", "PyPDF2"),
        ("pypi", "zope.interface"),
        ("go", "github.com/Golang/Mock"),
        ("go", "github.com/golang/mock"),
    ],
)
def test_lookup_is_case_and_separator_insensitive(ecosystem: str, source: str) -> None:
    candidates, note = suggest_alternatives(ecosystem, source)  # type: ignore[arg-type]

    if (ecosystem, source.strip().lower()) in {
        ("pypi", "zope.interface"),
        ("npm", "react"),
    }:
        assert candidates == []
        assert note == UNMAPPED_NOTE
    else:
        assert candidates
        assert note is None


def test_unknown_packages_never_fabricate_suggestions() -> None:
    for ecosystem, name in [
        ("npm", "totally-unknown-pkg"),
        ("npm", "is-odd"),
        ("pypi", "some-internal-lib"),
        ("pypi", "zope.interface"),
        ("go", "example.com/private/module"),
    ]:
        candidates, note = suggest_alternatives(ecosystem, name)  # type: ignore[arg-type]
        assert candidates == []
        assert note == UNMAPPED_NOTE


def test_ecosystems_do_not_bleed_into_each_other() -> None:
    # "mock" is a PyPI entry; npm lookup must not return the PyPI suggestions.
    npm_candidates, npm_note = suggest_alternatives("npm", "mock")
    pypi_candidates, pypi_note = suggest_alternatives("pypi", "mock")

    assert npm_candidates == []
    assert npm_note == UNMAPPED_NOTE
    assert pypi_candidates
    assert pypi_note is None


@pytest.mark.parametrize("bad_name", ["", "   ", "\n\t"])
def test_empty_package_name_is_rejected(bad_name: str) -> None:
    with pytest.raises(ValueError):
        suggest_alternatives("npm", bad_name)


def test_unknown_ecosystem_is_rejected() -> None:
    with pytest.raises(ValueError):
        suggest_alternatives("cargo", "serde")  # type: ignore[arg-type]


def test_normalize_lookup_name_handles_pep503_and_go_case() -> None:
    assert normalize_lookup_name("pypi", "PyPDF2") == "pypdf2"
    assert normalize_lookup_name("pypi", "zope.interface") == "zope-interface"
    assert normalize_lookup_name("pypi", "My_Package") == "my-package"
    assert normalize_lookup_name("npm", " React ") == "react"
    assert normalize_lookup_name("go", "github.com/Golang/Mock") == "github.com/golang/mock"


def test_suggested_candidates_are_models_serializable_for_api_responses() -> None:
    candidates, _ = suggest_alternatives("pypi", "nose")
    payload = [candidate.model_dump() for candidate in candidates]

    assert payload
    assert set(payload[0]) == {"ecosystem", "name", "reason", "notes"}
